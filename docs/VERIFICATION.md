# Verification record

## Current: procedural surface / daylight / furniture finish

`cities/reno_finish_v2/` adds optional hashed presentation data and one visual-only
kit layer: 3 lamps, 5 benches, 1 planter and 1 bin, batched into 1,632 triangles.
The actual exported sidewalk controls deterministic placement; full footprints
avoid roads, buildings, water, junctions, crossings and reserved 1.8 m local
walking strips. No new imagery/inference, external textures or geometry collision.

181 Python tests pass, including 12 new synthetic finish tests. Godot Compatibility
shader/rendering and integration pass: material/light presets apply and restore;
F6 hides/restores the layer, F9 compares only finish while retaining architecture.
All original static/water collision, 50 building colliders and 994 non-target
render states remain. Full-loop metrics still match baseline (705.71 m driven,
0.863 m max error, no loop contacts/resets or airborne/off-road frames). Driven
35.03 m captures and matched previous-pass/finished street views were reviewed.
See [CITY_FINISH.md](CITY_FINISH.md). Packages, captures and verification remain
ignored and local; earlier city packages are preserved.

## Current: first multi-building / street design pass

Local output `cities/reno_streets_v1/` is selected for normal play. Five new
artist-inferred façades use three reusable styles; the approved Masonic mesh,
source map and base city mesh remain byte-identical. First Street gains clipped
paved frontages, sidewalks, visual curbs, lane lines and three spaced illustrative
crossings. No new imagery or inference. Generated content remains ignored.

169 Python tests pass, including 11 synthetic design-tool tests. Godot checks
preserve the full static/water collision signature and all 50 building colliders;
67 selected render nodes are overridden and 994 others remain unchanged.
All three inspection-camera rays and inspection cycling pass. The full loop matches
baseline metrics (705.71 m driven / 0.863 m max error, no contacts/resets or
airborne/off-road frames). Driven captures after 35.03 m and fixed street/overview
comparisons were reviewed. Synthetic demo driving/concavity tests still pass.

Details: [CITY_DESIGN.md](CITY_DESIGN.md). New records:
`cities/reno_streets_v1/verification/`; local captures: `work/city_design_capture/`.
The earlier Reno package is preserved as fallback. No redistribution approval.

## Current: reusable city packages

Reno migrated to ignored `cities/reno/`, with byte-identical map/city/building
assets, source snapshots, approval and attribution. The game has no Reno-specific
asset paths or overrides; it loads the locally selected package. Fresh checkouts
default to the tracked synthetic demo. Old generated/source caches were untracked
without deleting local copies; previous Git history is unchanged.

158 Python tests passed locally. An isolated framework checkout, deliberately
excluding `cities/`, `generated/`, `maps/` and local selection, also passes
its Python suite (optional Reno checks skip), Godot import, full synthetic map
intersection/concavity/collision drive checks and package integration smoke.
Local Reno package checks preserve collision signature, 1,049 non-target visuals,
12 selected nodes and 18,278 replacement triangles. The full driving-loop check
still matches baseline (705.71 m / 0.863 m, no loop contacts/resets or airborne/
off-road frames). New records are local under `cities/reno/verification/`.
Rendered 35.03 m driven comparisons also pass.

Details/current commands: [CITY_PACKAGES.md](CITY_PACKAGES.md).
All sections below are historical, including earlier source-hash claims.

## Current: user-approved active-scene promotion

The user reviewed and approved the Masonic replacement. The normal entry scene
now loads it from `generated/masonic/`, independent of `work/`. Original blockout:
`game/baseline.tscn`. Base world, car, map, city mesh and route-test hashes unchanged.
140 Python tests pass, including active asset/approval and fallback/hash checks.
Active-scene integration smoke passed: identical static/water collision and
1,049 unchanged non-target render nodes. The unchanged full route test also
passed with baseline-matching metrics (705.71 m actual, 0.863 m max error,
zero airborne/off-road frames or driving contacts/resets). The source route
ledger was refreshed by this run; only its timestamp changed.
Rendered active-game driving/inspection checks passed; captures remain local
under `work/active_building_capture/`. Local integration approval is recorded
separately from historical preview gates, without redistribution approval.
See `building_integration_smoke.json` and [integration notes](BUILDING_CANDIDATE.md).

Earlier sections below record the pre-promotion milestones.

## Current addition: single-building Reno integration candidate

Created a **separate private copy** at `work/reno_masonic_candidate_verified/`.
Only Masonic Building visuals are overridden there; the active source project
and original route record remain unchanged.

* Source map/city mesh, car, world/collision code and original route-test script
  copied byte-identically against the existing verified hash ledger.
* Original entry scene retained as `game/baseline.tscn`; candidate entry uses a
  separate subclass of the unchanged world script.
* Exactly **12** target render nodes hidden, not deleted; **1,049** other
  original render nodes retain transform/visibility/bounds/surface counts.
* Exact **18,278-triangle** preview translated back into its OSM frame, no
  scale/rotation. Imported bounds/height/count checked.
* All **50 building colliders**, including the target's **five prisms**, remain.
  All static/water shape data, transforms and masks match the original runtime
  collision signature. No extra replacement collision.
* F6 visual comparison restores originals or enables replacement without
  double rendering or collision changes.
* Decorative relief validated inside a conservative **0.25 m** envelope;
  minimum envelope/reference-centerline distance **8.386 m**.
* Corrected an initially occluded inspection camera. Final source-footprint
  sightline and in-engine target-wall ray check pass; F7 inspection is clear.
* **138 Python tests passed**, including **nine new candidate tests**.
* Godot 4.6.3 integration smoke passed. Then the **unchanged original full-loop
  physics test** passed in the candidate: **705.71 m** actual travel on the
  **712.81 m** loop, **10,612** steps, **0.863 m** max tracking error,
  zero airborne/off-road frames, no driving contacts/resets, all four bridge
  sections traversed. River reset, rail impact and spawn reset also pass.
* Candidate route numeric metrics match the baseline; source route record is
  unchanged. All original map/mesh/gameplay/test hashes still match.
* Captured actual chase-view driving after **35.03 m**, with no position writes,
  contacts or resets, then froze car/camera for matched original/replacement
  views. Also captured a clear fixed street inspection. The source controls
  panel is hidden in screenshots only; attribution remains visible.
* No network, inference or photo textures. Private-candidate authorization is
  separate from earlier preview gates; no active-scene promotion or distribution
  approval. Generated project, assets and screenshots remain ignored under `work/`.

Details: [BUILDING_CANDIDATE.md](BUILDING_CANDIDATE.md).
Nonpixel verification: `building_candidate_result.json`.
Next gate: in-context visual review, not pixel-perfect depth reconstruction.
Earlier records below describe earlier milestones.

## Current direction: regularized close-enough building preview

The user clarified the goal: approximate visual likeness with **smooth,
contiguous architectural geometry and high-level detail**, not pixel-perfect
photogrammetry. The direct-depth accuracy blockers below do not prevent this
separate procedural/artist-guided approach.

Implemented `tools.regularized_building`, an editable bounded style profile and
a standalone Godot viewer, outside the active game.

* Reused the real Masonic Building OSM footprint and inferred 12 m/four-level
  height. Preserved the concave recess; no convex-hull substitution.
* Added regular framed/recessed openings, pilasters, sign bands, plinth and roof
  cornice as one continuous shell, not floating/copied photo geometry.
* **18,278 triangles**, **9,141 welded positions**, **seven materials**,
  **one connected component**, Euler characteristic **2**.
* **Zero** open/nonmanifold edges, inconsistent edge directions, duplicate
  triangles or degenerate triangles. Rechecked actual float32 exported glTF,
  welding intentional material/normal position splits.
* Deterministic adaptive wall-row stitching and constrained roof/base
  triangulation; no random displacement/depth noise.
* Finite unit normals; smoothing limited to 35° neighborhoods, preserving sharp
  architectural corners. Intentional narrow trim/bevel triangles remain.
* **129 Python tests passed**, including **11 new architectural tests**.
* **Godot 4.6.3** isolated import smoke passed: expected triangle count, seven
  material surfaces, one mesh instance and correct height. Orbit/zoom controls
  tested. Full-detail LOD forced for inspection.
* Captured overview/street/detail renders on RTX 4070, GL Compatibility, 4x MSAA;
  reviewed the clean silhouette and regular façade layout.
* No network, model inference, photo textures or raw-depth mesh. Palette/layout
  are artist-authored approximations based on local style review.
* Exact opening layout, unseen upper floors/sides, roof and showcase-face
  assignment remain inferred, not recovered from photos.
* Private preview under ignored `work/regularized_masonic_preview_final/`.
  Attribution/source caveats retained; no distribution/game-integration grant.
* Verified prior map, driving mesh, car, world and route-test hashes unchanged.
  No active-scene replacement or route-physics rerun.

Details: [REGULARIZED_BUILDING.md](REGULARIZED_BUILDING.md).
Machine-readable summary: `regularized_building_result.json`.
The next gate is visual review/proportion refinement, not matching every pixel.
Earlier records below describe the precise-depth experiments.

## Current follow-up: controlled pose-conditioned depth comparison

After committing/pushing the previous milestone as **881dbf2**, ran two cached
DA3-SMALL forward passes on the closer pair, plus a CPU-only camera-override
control. No source requests, weights downloads, dependency installs or upstream
source edits. All image-derived outputs remain private under ignored `work/`.

* Same two corrected RGB inputs, seed 7, **2 x 196 x 336** outputs, frozen **22**
  held-out correspondences; common secondary F-inlier subset **19** matches.
* Primary metric uses actual model-predicted depth at a source match, projected
  into the other image and compared to its observed feature. **No triangulated
  feature depth substituted**. Errors are at **960 x 540**, not meters.
* Unconditioned median depth reprojection: **27.71 / 26.52 px**.
* Camera-override control: **10.12 / 10.51 px**.
* Pose-conditioned: **9.74 / 11.04 px**.
* All 22 matches are evaluable in each direction/variant. **None is within 2 px**.
  Most improvement comes from camera imposition; conditioning itself is slightly
  better in one direction and worse in the other. No clear incremental benefit.
* The normal conditioned API call failed in automatic position-only Umeyama
  alignment: two centers have rank-1 covariance. A bounded local adapter now
  uses the pinned native processor/forward/output stages but **only** a positive
  pair-baseline ratio for depth scale before explicitly imposing the assumed
  cameras. No full similarity alignment, fabricated third camera or source patch.
* Raw network depth/cameras and normalized conditioning poses are saved in the
  conditioned NPZ for audit. The imposed baseline is arbitrary unit scale.
* Compensated upstream's row-only intrinsic resize so the actual processed K
  realizes physical pixel centers (`cx=167.5`, `cy=97.5`); checked processor
  output. This is interface adaptation, not recalibration.
* Reviewed independently normalized depth/confidence panels and held-out
  reprojection overlays. Display similarity does not establish depth accuracy.
* **118 Python tests passed**, including **11 new comparison tests**.
  Includes wrong-depth and known-camera tests, raw retention/baseline scaling,
  identical evaluation subsets, pixel-center sampling and processing gates.
* Recomputed adapter outputs from saved raw arrays; checked prediction hashes,
  frozen correspondence/report hashes, original/corrected photo hashes and
  earlier pose/depth records. They remain unchanged.
* Map, mesh, car, world and route-test hashes still match the prior verified
  driving loop. No mesh, map integration, metric calibration/scale or
  redistribution approval. No Godot physics rerun for this offline experiment.

Decision: **no clear conditioning benefit over camera-only control; not export
ready**. More independent geometry/calibration constraints are needed; any
training-only correction must preserve held-out evaluation.
Details: [CONDITIONED_DEPTH.md](CONDITIONED_DEPTH.md);
nonpixel summary: `conditioned_depth_result.json`.
Earlier records below describe earlier stages.

## Current follow-up: independent static-feature/relative-pose checks

Implemented `tools.feature_pose_review` using already-installed **OpenCV 4.11.0**.
Everything ran offline, with no model rerun, new dependency, mesh export or
playable-scene changes.

* Original DA3 pair: **11** mutual, ratio-tested, spatially filtered static
  matches; insufficient for the 40-match review minimum. **No pose fitted**.
  Higher-resolution exploratory checks gave 11/9 matches at 1440/1920 width.
* Corrected **two additional frames already downloaded**, in a new folder:
  `3081905175359222`, `358568366193854`. No source/API request.
* Closer pair: **90** filtered matches, deterministic **68 train / 22 held out**.
  Models fit training data only; no held-out refit or focal optimization.
* Metadata-K essential pose: **20/22** held-out matches pass the 1.5 px Sampson
  threshold; median Sampson error **0.275 px**, median two-view reprojection
  **0.192 px**, p90 **0.578 px**, median parallax **14.8°** at 960 x 540.
  All 20 held-out epipolar inliers have positive triangulated depth in both views.
* Three training subsamples: rotation spread <=**0.96°**, translation-direction
  spread <=**2.40°**. Held-out F inliers span 7/12 and 8/12 image grid cells.
  A single homography explains only **36.8%** of those held-out F inliers under
  its separate transfer-error test, so the review does not flag single-plane
  dominance. This is a heuristic, not rigorous model selection.
* **Focal length is still ambiguous**: fixed 0.8x and 1.3x focal hypotheses also
  explain 20/22 held-out matches at similar errors. No "best calibration"
  selected; `calibration_certified` and `metric_scale_known` remain false.
  The conditional pose applies to the closer pair, not the original DA3 pair.
* Visually reviewed corrected images, static-exclusion previews and feature
  overlay. Exclusions/descriptor boundaries and repeated ground patterns remain
  sources of uncertainty; feature matches are not independent ground truth.
* Retained exact correspondences, train split, camera hypotheses, tentative
  unit-baseline world-to-camera poses, diagnostics and provenance locally under
  ignored `work/`. No real image-derived pixels were added to Git.
* **107 Python tests passed**, including **12 new geometry-review tests**.
  Synthetic known-camera/planar tests are explicitly separate from real-image
  results. The optional OpenCV tests skip when the inference dependency is absent.
* Verified original eight photos, earlier three corrected images, source/
  rectification/depth records and earlier prediction hashes remain unchanged.
  Existing map, mesh, car, world and route-test hashes still match the verified
  loop. No new Godot physics run for this offline tool.

Outcome: **conditional relative pose plausible; focal calibration unresolved**.
A further pose-conditioned feasibility run could use metadata K as an explicit
unverified prior; metric export/map integration still requires independent
calibration/scale/alignment checks and applicable rights review.
Details: [FEATURE_POSE.md](FEATURE_POSE.md);
nonpixel summary: `feature_pose_review_result.json`.
Earlier records below describe earlier stages.

## Current follow-up: real-image offline DA3 facade-depth trial

Ran the pinned pretrained **DA3-SMALL** model on **two real, corrected Mapillary
frames**, not synthetic fixtures. Source: Masonic Building, contributor
`marker_geo`, 2022-03-30. The separately user-authorized private trial writes only
under ignored `work/mapillary_lodge_depth_trial_verified/`.

* Cached checkpoint only, HF offline flags, no downloads/API requests/dependency
  changes. Windows/Python 3.12, PyTorch 2.8.0+cu128, RTX 4070.
* Output **2 x 196 x 336** depth/confidence arrays and estimated cameras.
  Checked finite positive depth, finite confidence/cameras, invertible K and
  proper orthonormal rotations.
* Conservative hand-selected opaque-wall interiors exclude vehicles, trees,
  poles, glass and ground from diagnostics. They are not model input masks or
  independently validated segmentation.
* Selected-wall plane RMS / median predicted Z: **0.00303**, **0.000766**.
* Cross-view estimated depth discrepancy: **0.221% / 0.241% median**, with
  **2,900 / 2,779** samples inside the other selected wall region.
  This is **model self-consistency, not independently measured accuracy**.
* Checked the actual pinned upstream implementation: intrinsics-only
  conditioning is ignored when no extrinsics are available. No compass-derived
  poses were fabricated; cameras/depth remain unconditioned estimates.
* **Predicted focal lengths differ 24–36% from metadata-derived rectification
  intrinsics.** That unresolved disagreement prevents calibrated metric or
  map-integration claims, despite the low self-consistency residual.
* Reviewed RGB/depth/confidence previews. Depth separates the approximate wall,
  ground and foreground occluders; low-texture wall accuracy is not established.
* Latest observed cached load/inference ~**1.06 s**, ~**1,395 MiB** peak allocated
  GPU memory. Not a general benchmark. Optional unused gsplat warning remains.
* **95 Python tests passed**, including **10 new trial tests** for gates, masks,
  provenance, finite cameras/depth, world-to-camera reprojection conventions,
  intrinsic comparison and isolated/incomplete outputs. Model-free test
  predictions are synthetic mocks, separate from the real inference above.
* Verified the eight original photos, source capture JSON, three corrected
  photos and rectification JSON remain unchanged. Route map/mesh/gameplay/test
  hashes still match the prior verified loop.
* No mesh generated, no calibrated metric scale/poses, no OSM/photo alignment,
  no game integration or redistribution approval. No Godot physics rerun for
  this offline addition. Real image-derived outputs were not added to Git.

Decision: **depth feasibility demonstrated, not calibrated/game-ready geometry**.
Next prerequisite: independently checked static correspondences/calibrated poses
and scale/alignment before any façade export.
[Full details and commands](FACADE_DEPTH.md);
machine-readable summary: `facade_depth_trial_result.json`.
Earlier records below describe earlier stages.

## Current follow-up: offline radial undistortion trial

Implemented `tools.undistort_review` using NumPy/Pillow and the documented OpenSfM
perspective model. Executed on **three** downloaded Masonic Building frames;
no API requests, new dependencies, model inference or gameplay changes.

* Verified max-dimension focal normalization and `(w-1)/2, (h-1)/2` centering
  against the official OpenSfM geometry reference.
* Produced corrected PNGs, valid-sampling masks, attributed before/after sheets,
  and per-image pinhole intrinsics/provenance under ignored
  `work/mapillary_lodge_undistort/`.
* All three outputs have **100% valid source samples**, not full original scene
  coverage; edge content is lost and some stretching remains.
* Inspected comparisons: curb/façade curvature visibly improves.
* One **66-point curb trace** improved from **8.964 px to 2.991 px**
  orthogonal line-fit RMS (~66.6% reduction). The same original points are used
  before/after; exact points and extraction settings are retained locally.
  This is a selected-segment heuristic, not independent camera calibration.
* **85 tests passed**, including **12 new undistortion tests**.
* Original eight image hashes, source capture JSON and prior route-asset hashes
  remain unchanged. No Godot physics rerun for this offline-tool addition.
* Explicit user-authorized processing scope is limited to this private
  undistortion experiment. No source processing gate was silently changed;
  reconstruction and redistribution remain unapproved.

This partially resolves the distortion blocker, **not** missing roofline or
adjacent-façade coverage. No real-image DA3 inference or reconstructed geometry
has been produced. Full details: [UNDISTORTION.md](UNDISTORTION.md);
machine-readable summary: `undistortion_review_result.json`.
Earlier milestones below describe the state before this experiment.

## Current follow-up: real image download and visual review

Downloaded the eight shortlisted real Mapillary frames using the official
image-ID endpoint and `thumb_2048_url`. All returned **1920 x 1080** pixels,
matching creator **marker_geo**, sequence and non-panoramic perspective metadata.
No organization was reported. SHA-256 hashes were saved and rechecked.

* Reviewed the eight-frame contact sheet plus a full-resolution frame.
* Found overlapping portions of one street-facing façade, but **not confirmed
  adjacent-façade coverage**. Roofline/upper extents are cropped. Cars, trees and
  poles obscure some surfaces.
* Found **strong lens distortion**, despite the `perspective` API label.
  Reported radial coefficients are around `k1=-0.32`, `k2=0.085`. These are not
  calibrated, distortion-free pinhole inputs.
* **Rejected this raw set for corner reconstruction.** No inference, masks,
  metric scale, generated mesh, façade replacement or gameplay changes.
* Reviewed Terms 3(b), developer/commercial provisions and the official CC BY-SA
  help article. The local review uses the ordinary-user **CC BY-SA 4.0 default**
  as its documented license basis, not an invented API per-image license.
  Special-dataset exceptions/third-party rights are not independently cleared;
  no publication or derived-asset redistribution approval is claimed.
* The bounded downloader requires explicit network opt-in, validates selected
  IDs/provenance, blocks redirects, caps bytes/pixels/time and never forwards API
  credentials to the CDN. Partial runs cannot silently overwrite earlier files.
* Literal/URL-encoded token and signed-CDN-URL checks passed for saved review
  outputs. All actual pixels, contact sheets and detailed credits stay under
  ignored `work/mapillary_lodge_review/`; none were added to Git.
* All **73 Python tests passed**, including **7 new downloader tests**.
* Map, mesh, car, world and route-test hashes still match the verified route.
  Godot physics was not rerun for this offline-tool addition.

Machine-readable result: `mapillary_image_review_result.json`.
Next prerequisite: validated undistortion and better corner/roofline views.
The following live-discovery section records the earlier metadata-only stage.

## Current follow-up: authenticated live Mapillary metadata

The saved Windows token was located without printing it and supplied only to a
short-lived discovery subprocess. The previous assistant process had not inherited
the new environment setting. **One live authenticated metadata request succeeded.**

* Official `/images` endpoint, header authentication and the documented field
  set worked with the actual app token.
* **2,000 returned/usable image metadata records**, zero invalid/duplicate records.
  The result cap was reached: `truncation_suspected: true`, no pagination followed.
* Metadata-based review groups were found for **28** selected OSM buildings.
  This does not establish actual wall visibility, overlap or two visible façades.
* First manual-review candidate: **Reno Masonic Lodge #13**, **40 West 1st Street**,
  OSM way **386061225**. Selected group: **8 perspective frames**, **2022-03-30**,
  ~**34.6 m** baseline, ~**63.9°** bearing spread, all **1920 x 1080** and EXIF 1.
  No photos have been downloaded or inspected, and no processing rights approved.
* Real discovery metadata and the pending shortlist remain under ignored
  `work/mapillary_reno/`. No full real-data cache was added to the repository.
* Reran all **66 Python tests** successfully after the live query.
* Checked discovery outputs for both the actual literal credential and its
  URL-encoded form: **no credential leak found**. The token was never printed.
* Existing map, mesh, car, world and route-test hashes still match the previous
  verified route record; no gameplay or geometry changes, and no inference.
* Nonsecret live summary: `mapillary_live_discovery_result.json`.

The older offline-only verification below records the state before the token
was configured. Its missing-token blocker is no longer blocking this query.
Image inspection, license review, download, rectification where needed and
actual OSM/DA3 façade reconstruction remain unverified/unimplemented stages.

## Earlier addition: Mapillary metadata discovery (offline verification)

`tools.mapillary_discover` and `config/mapillary.json` now provide offline
planning, a bounded official API metadata query, sanitized cache replay, and
building/sequence ranking for manual review. No new dependencies or gameplay/
generated-asset changes were made.

Actually executed:

* Planned a query against the active Reno loop: **28 buildings**, with
  `PLANNED_NOT_QUERIED`, `coverage_known: false` and explicit missing-token blocker.
* Ran the full synthetic metadata fixture through the CLI: **8 metadata records**,
  one invented building and two metadata-coherent review groups.
  Replayed the sanitized cache successfully, offline.
  This is **not** real Mapillary content, visibility verification or Reno coverage.
* **66 Python tests passed**, including **23 discovery tests**. HTTP tests use
  mocked responses: header-only token handling, redirect rejection, bounded
  queries, error sanitization, no-request missing-token behavior, partial results,
  cache redaction/replay, sequence baselines, panorama flags and rights gates.
* Attempted live-mode startup without a token. It failed safely **before any
  authenticated request**, reporting that `MAPILLARY_ACCESS_TOKEN` is absent.
* Checked the current public API documentation for supported image fields,
  `Authorization: OAuth` header authentication, bbox size, the 2,000-result limit,
  and bbox pagination restrictions. Read the service's licensing/developer terms.
  The documented image metadata fields contain no per-image license field;
  the adapter leaves the license unconfirmed and processing permission false.
* Verified that the existing map, mesh, car, world and route-test SHA-256 values
  still match `docs/route_smoke_result.json`. The ~713 m playable route is unchanged.
  Godot physics was not rerun for this metadata-only addition.

Exact blocker: **`MAPILLARY_ACCESS_TOKEN_NOT_CONFIGURED`**.
Not verified: real authentication, server response compatibility under this app's
permissions, real Reno imagery availability, overlap, two visible façades or
source-image licensing. No images downloaded, no inference, no map/photo fusion.
Token setup and exact secure PowerShell commands: [MAPILLARY.md](MAPILLARY.md).
Machine-readable verification summary: `mapillary_discovery_result.json`.

## Current: Reno river/bridge loop (Godot 4.6.3)

Active inputs: `maps/reno_river_route/` plus `config/reno_route.json`.
The original `maps/reno_first_block/` is preserved.

* Real OSM river relation **5882288**, 50 buildings, 65 road sections and six
  bridge-tagged sections at three road crossings. Six unsupported/restricted
  roads remain skipped. One incomplete building relation is omitted with an
  explicit source warning, not incorrectly filled across a missing courtyard.
* Expanded south bounds include Court Street, permitting a continuous loop.
  Overpass returned 502/504. Bounded official OSM API bbox and full-river-relation
  requests succeeded; raw hashes/URLs are retained. No imagery/API credentials.
* Shapely **2.1.2**, Windows CPython 3.12 binary wheel, GEOS **3.13.1**, installed
  successfully. Polygon subtraction and constrained triangulation were run.
* **43 Python tests passed**, including terrain/water disjointness, island holes,
  ramps/shared endpoint heights, route graph/one-way behavior, source geometry
  completeness and batched export.
* **16 full-route Godot assertions passed** (`GODOT_ROUTE_SMOKE: 0 failures`).
  The car uses actual throttle/bicycle steering, with no position writes during
  the loop. Generated reference length: **712.81 m**; driven path: **705.71 m**
  (controller corner rounding and finish tolerance).
  **10,612 physics steps at 60 Hz**, max lateral error **0.863 m**,
  **0 airborne frames**, **0 off-road frames**, **0 resets**, and no building
  or rail contact during the loop. Both Sierra and Virginia crossings were
  traversed (four OSM bridge sections).
* Every reference route sample was ray-tested for actual road/deck support.
  Deliberate independent probes verified river-entry reset, no hidden ground
  underneath unbridged water, and guardrail collision.
* An initial bridge approach test caught a box-collider seam snag. The car's
  lower collider now has a small 12 cm chamfer; the entire loop was rerun after
  this change and passed without air time or artificial step-up teleportation.
* **17 existing real-map checks**, **14 synthetic-map checks**, and **11
  photo-geometry fixture checks** also passed with the updated gameplay code.
* Non-headless river/bridge preview rendered successfully and was inspected.
  Current preview: `.tools/scene_preview.png`.
* Machine-readable runtime metrics and exact asset hashes:
  `docs/route_smoke_result.json`. Exporter route status remains
  `generated_not_yet_physics_verified` on regeneration; the separate runtime
  record, not an exporter claim, establishes which exact assets were tested.

All water/deck elevations, bank profiles, rails and approach geometry are
**inferred** (water -3 m, deck +1.5 m, 22 m approaches). Horizontal boundaries and
centerlines are OSM-derived. This is not a surveyed bridge/terrain model, a
real-world navigation system, or an AI reconstruction. Only the marked loop is
fully driving-verified; remaining streets, lane/turn restrictions and terrain
accuracy are not verified. No Mapillary images or inference were used.

## Earlier real area: Reno, 39.525849, -119.812979

This earlier scene used **real OSM vector data**, not synthetic examples.
The following sections record earlier milestones.

* Live Overpass download succeeded on 2026-12-03, using the default endpoint over
  GET. Query bbox: west/south/east/north
  `[-119.814729, 39.524499, -119.811229, 39.527199]` (~300 m square).
  Full edge-building outlines extend the generated ground to ~475 m.
* 181 normalized source features cached; 42 building footprints and 42 drivable
  road sections exported. 13 unsupported features explicitly skipped.
* All 42 building heights are inferred: 14 from levels, 28 from the 9 m default.
  Colors/roofs/flat terrain remain inferred; no photos or AI were used for this
  map. Bridges, river and slopes are not reconstructed; routes may be disconnected.
* Portable offline inputs and license: `maps/reno_first_block/`.
  Raw response cache: `data/reno_first_block/overpass.json`.
* **32 Python tests passed**, including the actual cached Reno snapshot,
  GET/POST selection, network opt-in and non-JSON cache rejection.
* Godot **4.6.3** imported the real exported glTF successfully.
* **17 real-data Godot checks passed** (`GODOT_LAYOUT_SMOKE: 0 failures`):
  real-data provenance, origin, collider counts, stable IDs, meter scale and
  orientation, top-down camera, grounded clear spawn, a collision-free 20 m
  drive, building impact/blocking and reset.
  Road test: `osm/way/14389066/line/0`.
  Building impact test: `osm/way/1323697622`.
* Non-headless render preview succeeded. The top-down output was inspected:
  real footprint layout, streets and OSM attribution are visible.
  Current preview: `.tools/scene_preview.png`.
* Not checked: all streets/intersections, continuous area connectivity,
  photographic resemblance, terrain/bridge correctness, or Mapillary coverage.
  No Mapillary imagery has been requested or used.

Downloader investigation: POST attempts received HTTP 502 or non-JSON responses;
one GET attempt also hit a transient 502. The successful GET request was cached,
and subsequent generation/testing was offline. There is no automatic retry loop.

## Map-first blockout verification (Godot 4.6.3)

At that earlier stage, the bundled scene was an **invented GeoJSON map fixture** with three
buildings (including an L-shaped footprint), two roads and an orthographic
north-up overview. It is not real OSM coverage or an AI reconstruction.

* **27 Python tests passed**: all original checks plus projection scale/axes,
  tag-derived heights, concave triangulation, reversed rings, stable IDs/spawn,
  courtyard rejection, bridge-road rejection, licensing/provenance, enrichment
  targets, Overpass bbox limits, road clipping and cached-response normalization.
* Godot 4.6.3 imported the new glTF successfully.
* **14 map integration assertions passed** (`GODOT_MAP_SMOKE: 0 failures`):
  synthetic labeling, multiple colliders/roads, top-down camera, stable mesh
  names, geographic scale and height, driving/turning through the intersection,
  road support, building impact, open concave recess and reset.
* The original **11** photo-geometry fixture integration checks also passed
  against the updated gameplay loader before switching to the new map fixture.
* Non-headless map preview rendered successfully and was visually inspected.
  Historical preview filename: `.tools/fixture_preview.png`.
* **Not run:** live Overpass download or real-area coverage validation. No target
  location was specified. Downloader/network behavior beyond synthetic response
  normalization is unverified.
* **Not implemented/run:** Mapillary discovery, image download or map/photo fusion.
  `enrichment_targets.json` has empty candidate lists, not reconstructed façades.

## Current target: Godot 4.6.3

Updated the documented engine/download commands to **Godot 4.6.3 Standard**.
Preserved the editor's Godot 4.6 project settings. Reverified using
`4.6.3.stable.official.7d41c59c4`:

* Headless editor import succeeded.
* All **11 Godot integration assertions passed**, including scale/orientation,
  driving around the corner, road support, building collision and reset.
* All **12 Python tests passed**.
* Non-headless OpenGL render-preview test succeeded on the RTX 4070.

The initial verification record below used Godot 4.5.1; the current supported
and documented target is 4.6.3.

## Initial milestone verification

Workspace initially contained only `.git`; no existing project or imagery was
overwritten. Runs used Windows PowerShell, CPython 3.12.10, and Godot
4.5.1.stable.official.f62fdbde1 Standard. Python 3.14 was the system default;
the stale Python launcher entry for 3.12 did not initially resolve. Installing
3.12 with the Python install manager allowed an isolated `.venv`.

## Executed successfully

* Core NumPy 1.26.4 and Pillow 11.3.0 CPython 3.12 Windows binary wheels installed.
* Analytic four-view fixture generated, with noisy depth, calibrated poses,
  opaque-wall masks and synthetic colors. **No AI inference produces this map.**
* Masked backprojection, shared-world plane fitting, orientation, metric
  reference scaling, color sampling, embedded glTF export and provenance saved.
  Fixture building: nominal 14 x 12 x 9 m; fitted height ~8.83 m (98th percentile).
* **12 Python tests passed**: dimensions/right-handed orientation, plane quality,
  glTF binary ranges/alignment, provenance, scale change, unresolved scale,
  pixel-endpoint scaling including resized images, source permission/path
  validation, mask validation, camera validation, missing
  face rejection, and controlled synthetic geometry/color sensitivity.
* Godot headless editor actually imported the generated glTF, without final
  import/script errors. An initial scan also saw upstream Git LFS placeholder
  imagery; `.gdignore` files now exclude offline working/dependency folders.
* **11 Godot integration assertions passed** (`GODOT_SMOKE: 0 failures`):
  PackedScene import, named façade, +Y height, ~14 m width, Z=0 front face,
  driving/steering around corner, collision-free route, grounded car,
  building contact, blocked movement instead of tunneling, and reset.
* Non-headless game launched for 120 frames with OpenGL 3.3 on RTX 4070,
  NVIDIA driver 617.42; no game/runtime errors. This is not a claim of a human
  WASD playtest; driving/collision verification used automated controls inside
  the actual Godot physics loop.
* Rendered a non-headless overview screenshot and inspected it: the two
  flat-color faces, roof, road, car and synthetic-fixture HUD are visible.
  Local preview: `.tools/fixture_preview.png`.

## Not demonstrated

* **Real-photo image-to-mesh and real-photo input sensitivity:** no local
  rights-cleared street photos exist. Supply the capture described in `INPUT.md`.
  Synthetic sensitivity tests are not evidence of real reconstruction quality.
* Recognition of a real street corner, photographic color accuracy, reliable
  real-world scale from noisy model depths, and real-capture plane quality.
* CPU inference, other GPUs, larger batches, automatic segmentation, calibrated
  camera conditioning on a real capture, and a KartaView adapter.

## Executed model/runtime check

DA3-SMALL's pinned real pretrained checkpoint was downloaded and successfully
ran on the four analytic **RGB images**, not on the analytic depth fixture.
The offline rerun also succeeded. The actual pipeline adapter returned depth,
confidence, intrinsics, world-to-camera poses, resized RGB and aligned index
masks, and wrote an independent NPZ under `.tools/model_smoke/`.

* PyTorch **2.8.0+cu128**, torchvision **0.23.0+cu128**, CUDA **12.8**.
* Native PyTorch attention, ray-pose head, no xformers, no CUDA source compilation.
* Batch **4 x 252 x 336**, finite positive depth, correct camera/mask shapes.
* Peak allocated GPU tensors **1,465.34 MiB**; not total driver/process VRAM.
* Exact latest result: `model_smoke_result.json`.
* Tested dependency resolution captured in `config/windows-py312-constraints.txt`.
  MoviePy 1.0.3 and antlr runtime 4.9.3 built pure-Python wheels successfully.
  Upstream metadata still lists intentionally uninstalled full-app dependencies;
  this is a validated inference-only subset, not a complete upstream installation.

This demonstrates pretrained inference and adapter compatibility on Windows,
**not a real location reconstruction**. No model-produced mesh was substituted
for the bundled analytic fixture, and no real-image input-change test is claimed.

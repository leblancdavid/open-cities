# Verification record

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

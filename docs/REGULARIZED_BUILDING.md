# Close-enough, clean architectural preview

**Current direction:** preserve a plausible building silhouette and major
architectural features, without trying to reproduce every source-image pixel.
Generate regular surfaces instead of exporting a noisy depth point cloud.

The first isolated preview uses the Masonic Building's real OSM footprint,
including its concave outline, with a photo-guided **artist-authored** façade
style. It is a deliberately approximate first pass, not an AI reconstruction
or a claim that the inferred window arrangement matches the real building.

## View it

Private outputs: `work/regularized_masonic_preview_final/`.

* `overview.png`: outline, roof, corners and overall massing.
* `street.png`: street-distance proportions and aligned façade bays.
* `detail.png`: planned reveals, frames, pilasters and sign bands.
* `building.gltf`: one closed building mesh, seven material primitives.
* `building_preview.json`, `mesh_geometry.json`: construction/provenance and
  welded geometric topology.
* `godot_smoke.json`, `ATTRIBUTION.md`: engine checks and source credits.

**Geometry:** 18,278 triangles, 9,141 welded positions, one closed component.
Prototype budget: 26,000 triangles. This is a detailed single-building preview,
not yet a city-scale LOD/performance target.

The 12 m height is inherited from the existing map's inference from four OSM
levels, not independently measured. The base footprint is preserved; deliberate
cornice/pilaster outsets extend slightly beyond it.

## What “smooth and contiguous” means here

* Flat wall panels, straight horizontal bands, consistently aligned openings.
* Door/window reveals, frames and pilasters are part of the **same shell**,
  not disconnected boxes hovering over a wall or coplanar overlay polygons.
* Small planned bevels, bounded depth offsets and repeated architectural bays.
  No pixel-level depth noise, random perturbation, spikes or loose triangles.
* Adaptive rows are stitched with shared boundary positions. Roof/base
  constrained triangulation respects every boundary segment—no hanging vertices
  or hidden T-junctions where roofs meet subdivided walls.
* Normal smoothing is limited to a **35°** neighborhood with area weighting.
  Real architectural corners stay crisp rather than globally melted/rounded.
* Seven opaque palette materials, no photo textures, transparency holes,
  exact copied logos or material overlays that fight for the same depth.
* Full-detail rendering is forced in this preview. Independently simplifying
  each material's mesh can break shared boundaries; future LODs need coordinated
  generation and the same topology checks.

Intentional narrow bevel/trim triangles exist. “Clean” does not mean every
triangle has the same aspect ratio, nor that every roof triangulation edge is
visually meaningful. Interior triangulation is not a jagged building silhouette.
Topology tests also are not an exhaustive arbitrary 3D self-intersection proof.

## Which details are supported vs inferred

**Source-supported foundation:** stable OSM building ID/footprint and four-level
tag; manual local photo review of warm wall panels, light pilasters, framed dark
openings and ground-level signage style.

**Artist-inferred:** exact opening dimensions/positions, upper floors, unseen
walls, roof/cornice, palette values and which façade gets showcase treatment.
The north-facing showcase edge is a heuristic, not calibrated image/map
registration. Textures/pixel colors are not sampled from photographs.

This version prioritizes a regular visual language; recognition and proportions
still need human review. Fine-tuning the profile is appropriate, not further
photogrammetric calibration as a prerequisite for this approximation.

## Generate and inspect (PowerShell)

Uses existing NumPy, Pillow and **Shapely 2.1.2 / GEOS 3.13.1**. No inference
environment, token, model download or network is needed. Configuration:
`config/regularized_building.json`.

```powershell
.\.venv\Scripts\python.exe -m tools.regularized_building `
  --output work\regularized_masonic_preview_new --allow-private-preview

$Godot = (Resolve-Path ".tools\godot-4.6.3\Godot_v4.6.3-stable_win64_console.exe").Path
& $Godot --headless --editor --path work\regularized_masonic_preview_new --import
& $Godot --headless --path work\regularized_masonic_preview_new --script res://preview.gd -- --smoke
& $Godot --path work\regularized_masonic_preview_new --script res://preview.gd
```

Controls: **1 overview / 2 street / 3 detail**, arrow keys orbit, mouse wheel zoom.
For automatic screenshots and exit:

```powershell
& $Godot --path work\regularized_masonic_preview_new --script res://preview.gd -- --capture
```

Generation requires a new/empty output directory and refuses overwrites.
The generated preview is a **separate Godot project**. It does not load
`game/main.tscn`, overwrite `generated/`, replace collisions or alter controls in
the driving game. The source center is recorded for future placement in the map.

## Checks actually executed

* **129 Python tests passed**, including **11 architectural-generation tests**.
* One connected, outward-oriented shell; **zero** boundary/nonmanifold edges,
  inconsistent edge directions, duplicate faces or degenerate triangles.
* Euler characteristic **2**, positive signed volume.
* Rechecked the **actual exported float32 glTF**, welding identical positions
  across deliberate material/normal splits. It remains closed and contiguous.
* Normals finite/unit-length; no texture/image dependencies in the glTF.
* Concave footprint preserved; no convex-hull filling of the recess.
* Deterministic construction, bounded detail/budget, no random deformation.
* **Godot 4.6.3 import smoke passed**: one mesh instance, seven surfaces, expected
  triangle count and height. Orbit/zoom controls tested in-engine.
* Rendered and visually reviewed overview, street and detail views on the
  RTX 4070 with GL Compatibility and 4x MSAA.
* Existing map, driving mesh, car, world and route-test hashes are unchanged.
  The ~713 m route's physics was not rerun because no active gameplay asset changed.

Machine-readable record:
[regularized_building_result.json](regularized_building_result.json).

## Source/rights boundary

Retain **© OpenStreetMap contributors / ODbL-1.0** attribution for the footprint.
Private style-reference photos: **marker_geo via Mapillary**, source IDs
`3081905175359222` and `358568366193854`, ordinary-user CC BY-SA 4.0 default
under Mapillary Terms 3(b), subject to the earlier source/dataset/third-party
caveats. The preview retains source links and modification descriptions.

No source photo pixels, textures or pretrained depth mesh are included.
Artist-authored procedural geometry does not automatically settle every
distribution/licensing issue. Outputs remain private under ignored `work/`;
no blanket redistribution or game-integration approval is recorded.

## Next step

Judge this preview at driving distance and adjust the recognizable façade
proportions/style—not pixel alignment. If the direction is accepted, prepare a
single-building map-integration candidate with simple collision, then rerun
route/import checks before changing the active scene. Add lower-detail profiles
and shared-boundary-preserving LODs before scaling this to many buildings.

**Executed follow-up:** the [private Reno integration candidate](BUILDING_CANDIDATE.md)
now places this exact preview mesh into a copy of the driving scene. Original
collision and all non-target visuals are preserved, and the unchanged full-loop
physics test passes with baseline-matching metrics. After user review and
approval, this replacement is now also enabled in the normal game, with F6
comparison and F7 inspection. The original blockout is `game/baseline.tscn`;
base map and collision code remain unchanged.

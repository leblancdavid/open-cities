# One-building Reno driving-scene candidate

**Superseded packaging:** the approved building now lives in the ignored local
city package `cities/reno/`, not a city-specific game subclass. The normal game
loads it through the reusable city loader. See [CITY_PACKAGES.md](CITY_PACKAGES.md).
This document records the earlier integration/promotion workflow.

## Update: approved and integrated into the normal game

After reviewing the candidate, the user approved promotion. **Restart the normal
game** (`--path .` / Godot F6) to load the replacement by default.
In-game **F6** still toggles original/replacement; **F7** shows the building directly.
The unchanged original scene remains at `game/baseline.tscn`.

`game/main.tscn` now uses `game/architectural_world.gd`, a thin subclass of the
tested visual-override script. The actual model and local approval/provenance
manifest live in `generated/masonic/`; the normal game no longer depends on
anything in `work/`. Base `game/world.gd`, car, source map, city mesh and route
test remain unchanged. No redistribution approval is implied.

Verification rerun **on the active default scene**: 140 Python tests passed;
all integration checks passed (identical collision, 1,049 unchanged non-target
visuals); full route passed with the same 705.71 m / 0.863 m metrics and no
loop contacts/resets or airborne/off-road frames. Active-game rendered driving
comparisons were also captured after 35.03 m without contacts/resets.
Results: `docs/building_integration_smoke.json`, `docs/route_smoke_result.json`;
local screenshots: `work/active_building_capture/`.

Recheck (using the Godot executable variable defined below):

```powershell
& $Godot --headless --path . --script res://tests/godot_building_integration_smoke.gd
& $Godot --headless --fixed-fps 60 --path . --script res://tests/godot_route_smoke.gd
& $Godot --fixed-fps 60 --path . --script res://tests/godot_building_integration_capture.gd
```

The following sections record the **earlier candidate milestone**, before approval.

**The regularized Masonic Building is now placed in a private copy of the Reno
driving scene.** It has passed the original full-loop physics test and separate
collision/visual-isolation checks. The active source project remains unchanged.

This is the next step after the [isolated preview](REGULARIZED_BUILDING.md),
not an automatic promotion of artist-inferred geometry into the main game.

## View or drive the candidate

Local project: `work/reno_masonic_candidate_verified/`.

```powershell
$Godot = (Resolve-Path ".tools\godot-4.6.3\Godot_v4.6.3-stable_win64_console.exe").Path
& $Godot --path work\reno_masonic_candidate_verified
```

Original **W/S, A/D, R and Tab** controls remain. Added private-candidate controls:

* **F6**: toggle the original blockout / regularized building at the same position.
* **F7**: toggle a street inspection camera / normal driving camera.

The original source scene is also retained, byte-identical, at
`res://game/baseline.tscn` inside the candidate project. Launch the unchanged
source project normally for the existing verified map; it was not replaced.

Local visual evidence:

* `docs/visual_comparison.jpg`: original/replacement, inspection and driven views.
* `docs/context_replacement.png`, `docs/context_original.png`: fixed street view.
* `docs/driven_replacement.png`, `docs/driven_original.png`: fixed chase view
  after **35.03 m of actual steering/throttle driving**, without position writes.

For paired screenshots only, the large source controls panel is hidden so it
doesn't obscure the façade. Source attribution and candidate provenance remain
visible. Normal interactive driving keeps the original HUD. The car/camera are
frozen only **after** reaching the capture point, giving identical comparison views.

## What is—and isn't—changed

* All source map data, road/water geometry, car script, world/collision code and
  original route test are copied **byte-identically** into the candidate.
* Only **12** original render nodes belonging to OSM way **386061225** are hidden
  while the replacement is enabled. They are not deleted.
* The original **1,049 non-target render nodes** retain their transforms,
  visibility, bounds and surface counts.
* The replacement is the same **18,278-triangle** closed preview mesh. Its saved
  source-center translation restores it to the OSM frame; rotation/scale remain
  identity. Imported bounds, height and triangle count were checked in Godot.
* All **50 building colliders**, including the Masonic Building's original
  **five collision prisms**, remain. No replacement collider is imported.
* Static/water collision shapes, transforms, disabled flags and layer/mask
  configuration match the original scene's runtime signature.
* F6 changes visibility only. It neither changes collision nor double-renders
  the original/replacement surfaces.
* Physics stays simple: small decorative outsets/recesses do **not** add
  collision detail. The verified body footprint remains authoritative.

A **0.25 m conservative decorative envelope** contains all preview vertices in
plan view. It stays **8.386 m from the reference route centerline**. This is a
source-map centerline clearance, not a surveyed curb/car clearance.

The first inspection-camera placement was occluded by an opposite building.
The final builder chooses a clear source-footprint sightline; Godot ray checks
also confirm that the final inspection camera sees the selected wall first.

Viewport 4x MSAA and full-detail LOD inspection are enabled in the candidate.
This is not a city-scale LOD or real-time performance benchmark.

## Reproduce from source tools

If the private standalone preview is absent, generate it first:

```powershell
.\.venv\Scripts\python.exe -m tools.regularized_building `
  --output work\masonic_preview_new --allow-private-preview

.\.venv\Scripts\python.exe -m tools.building_candidate `
  --building-preview work\masonic_preview_new `
  --output work\reno_masonic_candidate_new --allow-private-candidate

& $Godot --headless --editor --path work\reno_masonic_candidate_new --import
& $Godot --headless --path work\reno_masonic_candidate_new --script res://tests/godot_building_candidate_smoke.gd
& $Godot --headless --fixed-fps 60 --path work\reno_masonic_candidate_new --script res://tests/godot_route_smoke.gd
& $Godot --fixed-fps 60 --path work\reno_masonic_candidate_new --script res://tests/godot_building_candidate_capture.gd
```

The builder requires a matching, passing source route ledger, matching preview
hashes and footprint/height placement. It rejects modified baseline assets,
out-of-envelope geometry, ambiguous target names, source/asset output
directories and nonempty destinations. It copies only an explicit file whitelist,
not the repository, model caches, photos or `.godot` state.

`candidate.json` is the immutable **build manifest**, initially marked pending
engine checks. Later check results live separately under the candidate's `docs/`:
`candidate_smoke.json`, `route_smoke_result.json` and `candidate_capture.json`.
The route script is unchanged and writes only inside that private project.

## Executed verification

**138 Python tests passed**, including **nine candidate-builder tests**.
Those cover opt-in, no overwrite/protected paths, exact source copies, source
ledger mismatch, asset hashes, placement, decorative-envelope outliers and
unoccluded camera selection.

Godot **4.6.3** integration checks passed:

* Runtime collision signature matches the copied original scene.
* All non-target visuals unchanged; only the selected render nodes toggled.
* Replacement import, identity rotation/scale, location, height and count correct.
* Selected original wall still collides at its original footprint.
* Clear inspection-camera sightline; no extra collision or double rendering.

The **unchanged original route test** then passed in the candidate:

* Reference loop **712.81 m**; actual travel **705.71 m**, **10,612** physics steps.
* Maximum tracking error **0.863 m**, matching baseline numeric metrics.
* No building/rail contacts or resets during the loop.
* **Zero airborne/off-road frames**; all four OSM bridge sections traversed.
* River-reset, bridge-rail impact and spawn-reset checks still pass.

All original source hashes and the original route record remain unchanged.
Machine-readable summary: [building_candidate_result.json](building_candidate_result.json).

## Scope and next decision

This separately authorized **private map-copy experiment** preserves the earlier
preview's permission flags; it does not silently convert them into production or
redistribution approval. Footprint: © OpenStreetMap contributors / ODbL-1.0.
Style reference: marker_geo via Mapillary, ordinary-user CC BY-SA 4.0 basis with
the earlier dataset/third-party-rights caveats. Credits are retained in
`candidate/ATTRIBUTION.md` and the candidate HUD.

There are no photo textures, exact copied logos, new imagery requests or inference.
Upper floors, opening positions, unseen sides, roof and palette remain
artist-inferred approximations. All generated assets/screenshots stay under
ignored `work/`; they are not added to Git or the active map.

Next: review the in-context proportions, then decide whether to promote this
single visual replacement. Coordinated lower-detail profiles and more building
types remain separate follow-ups.

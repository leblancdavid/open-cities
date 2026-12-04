# Mapped spaces, river surface and distant ridges

Selected local candidate: `cities/reno_landscape_preview_v2/`, built from
`cities/reno_typography_v1/` via `cities/reno_scenery_current_v2/`.
It preserves the newer sign-lettering pass. The first preview was built against
`cities/reno_riverfront_grounding_v4/`; all earlier packages are unchanged.

## Visible changes

* Replanned the earlier scenery review against the current architecture,
  paving, props and riverfront, rather than selecting the old scenery snapshot.
* 25 mapped areas: eight parking, four park, eleven grass, one woodland and
  one plaza; about 10,307.8 m² of surfaces, 22 inferred trees and 2,858 triangles.
  No unmapped gap patches were selected. No driveways or access claims are added.
* Continuous inherited riverbank meadow geometry is now reserved by scenery
  planning, as well as individual planting footprints.
* Opaque river shading has low-amplitude moving ripples, distance-faded detail,
  sky reflections and a muted bank-to-channel colour transition. It changes no
  water geometry, elevation, collision, reset volume or bridge geometry.
* A procedural gradient sky includes two hazy ridge silhouettes, higher to the
  west and lower to the east. These are artist-inferred Great Basin scenery,
  **not surveyed Reno topography**. They are an infinitely distant sky, not
  traversable mountains; there is no added mesh, shadow caster or camera-far edit.

The shoreline lookup encodes distance to the existing mapped water boundary,
not actual water depth. It also includes the source water's artificial map-edge
boundary. There is no bathymetry, foam simulation, screen-space reflection,
transparency, displacement, imagery download or runtime inference.
The new trees use the existing static scenery kit; inherited street vegetation
retains its existing gentle wind.

## Reusable pipeline

First use the review/approval workflow in [CITY_SCENERY.md](CITY_SCENERY.md)
against the latest city. Then add landscape presentation to a separate package:

```powershell
.\.venv\Scripts\python.exe -m tools.city_atmosphere `
  --city cities\my_scenery_city\city.json --output cities\my_landscape_preview
```

`tools/city_atmosphere.py` copies every inherited hashed asset unchanged and
creates a 256 × 256 shoreline-distance PNG, a new presentation JSON and a
provenance report. It requires mapped water and an existing daytime finish.
Existing, nested and repeat destinations are rejected. Saved selection is not
changed by generation. Both Python and Godot validate the bounded presentation
data and hashed texture reference.

`game/landscape_presentation.gd` applies the river shader only to the original
`mapped_water` mesh. Other water-like objects/materials are not guessed.
Packages without the opt-in presentation field retain their existing appearance.
F6/F9 restore the original water material/background and stop river animation.
Lighting, architectural glazing and all existing comparison controls are retained.

## Verification

* All **330 Python tests** pass, including shoreline-distance determinism,
  internal-triangle-edge removal, invalid profiles, output guards, inherited
  hash preservation and continuous meadow exclusions.
* Native Godot import, scenery and building-integration checks pass. All
  **139 inherited files** remain byte-identical, 50 building colliders remain,
  and the collision signature is unchanged.
* Native Compatibility-renderer landscape checks pass, including F6/F9,
  fixed-time identical renders and changed water pixels with changed flow time.
  Vegetation and signal clocks are frozen for these comparisons.
* Full steering/throttle loop: **705.71 m**, maximum lateral error **0.863 m**,
  all four bridge sections, zero airborne/off-road frames. River reset and
  deliberate bridge-rail impact tests also pass.

Review: `work/reno_landscape_review_v2/`. Its mapped candidates are identical to
the first review, verified before rebasing onto typography.
Paired river renders and initial driving view: `work/reno_landscape_capture_v3/`.
Park/parking overview renders of the identical scenery geometry:
`work/reno_landscape_lots_v1/`.
Final integration log: `work/reno_landscape_integration_v2.log`.

```powershell
& $Godot --path . --script res://tests/godot_landscape_smoke.gd -- `
  --city=res://cities/reno_landscape_preview_v2/city.json `
  --capture-output=res://work/my_landscape_capture
```

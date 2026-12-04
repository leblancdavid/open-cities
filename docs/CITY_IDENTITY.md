# First building-identity pass

This first pass is preserved in `cities/reno_identity_v1/`. The selected package
now includes [civic and parking contrast](CIVIC_PARKING.md) in
`cities/reno_civic_parking_v2/`. The previous
`cities/reno_frontage_v3/` remains untouched as the fallback. This is deliberately
one prominent building for visual review, not a citywide facade replacement.

## Visual design

The previously blank 13-storey apartment block beside First Street now has:

* Pale limestone-like walls, warmer trim and a darker base.
* Paired upper windows with a consistent centre pier.
* Shallow horizontal belts every three upper storeys.
* A capped parapet with its roof plane recessed 0.85 m.

The OSM building name is The Palladio. The facade/palette/roof details above
are **artist-inferred**, not a surveyed or photo-matched depiction of it.
No new photographs, textures, models, brands or inference were used.

The original footprint, 13 source levels and **39 m maximum height** are retained.
The parapet does not add height above the source roof; its inner return and
lower roof plane form part of the same closed shell. The concave source outline
is retained rather than filled with a rectangular/convex approximation.

Existing Masonic/five frontage shells, kit geometry, furniture, road/paving
assets and presentation profile are byte-identical to the fallback. The package
adds one render override, plus its hashed plan/report/attribution updates.
All collision remains sourced from the unchanged map.

## Reusable implementation

`config/architecture_styles.json` adds `limestone_residential`, with optional
paired-window, storey-band and recessed-parapet settings implemented by
`tools/regularized_building.py`. Legacy profiles retain their old geometry.
The identity profile has an explicit 60,000-triangle ceiling; the other profiles
retain their lower budgets. The new local shell uses **56,650 triangles**.

`tools/city_design.py` retains existing inspection/capture views in subsequent
passes, avoids repeatedly appending stage names to the city title, and deduplicates
shared inferred-design credits.

Synthetic example, with no private city dependency:

```powershell
.\.venv\Scripts\python.exe -m tools.city_design `
  --city examples\demo_city\city.json --plan examples\identity_plan.json `
  --output cities\my_identity_demo --allow-private-design
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_building_integration_smoke.gd -- --city=res://cities/my_identity_demo/city.json
```

Real city selections remain in ignored package-local data. Existing destinations
are rejected; no private generated content is added to framework source.

## Verification and review

* **210 Python tests pass**, including seven identity/roof/package tests.
* New shell: one connected solid, Euler characteristic 2, no open/nonmanifold,
  duplicate, degenerate or inconsistently oriented edges/faces.
* Godot 4.6.3 Compatibility import, rendering, integration and F6/F9 checks pass.
* All 50 building colliders remain; collision signature is still
  `f885da32ab3c4b9719c95f3767422e3293223ce40d795fae02bc92e9ae78ece9`.
* 958 non-target source render nodes remain unchanged; 36 former blockout nodes
  are now intentionally replaced by the new shell.
* Moving-camera shadow probe: **0 incorrect / 0 changing samples** across
  1,264 observations, including 348 shared sample positions.
* Full loop: **705.71 m** actual travel, **0.863 m** maximum lateral error,
  all four bridge sections, no loop contacts/resets or airborne/off-road frames.
  Deliberate river reset and bridge-rail impact probes pass.
* The independently generated synthetic identity package passes Godot integration
  and 16.35 m of real-control driving, grounded and without contact.

Local evidence:

* `work/identity_v1/`: street-direction, roof and tower context renders.
* `work/frontage_v3/street_east.png`: matching pre-identity street view.
* `work/identity_driven_tower_v1/`: chase capture after **55.90 m** of actual
  steering/throttle travel; no position writes, contact or reset.
* `work/shadow_identity_v1/`: camera-only shadow probe results.
* `cities/reno_identity_v1/verification/`: package integration/driving records.

`tests/godot_identity_capture.gd` drives toward the newest reusable designed
building before capturing. It accepts `--city=res://.../city.json` and
`--capture-output=res://work/...`.

F6 compares to the original blockout. F9 retains the current architectural shells
and hides additive kit/surface finish, not the previous package's shell. Use the
fallback package for an exact pre-pass comparison. No redistribution approval
is implied by this visual work.

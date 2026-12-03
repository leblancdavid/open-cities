# Shadow coverage and curb-local paving

Local selection: `cities/reno_render_fixed_v1/city.json`. The source
`cities/reno_finish_v2/` and earlier packages remain untouched and ignored by Git.
No storefront or facade variety is added in this repair.

## Camera-dependent shadows

The sun was fixed, not following the car. The Compatibility renderer's default
20 m directional caster-depth extension clipped tall buildings in camera-fitted
shadow cascades. The 100 m shadow range also faded shadows too close to inspection
views. Disabling ground shadow casting did not resolve the fault.

`game/world.gd` now fits caster depth from static map building heights, ground/
water elevations and sun elevation, with a margin. Reno uses 104 m caster depth,
at least 180 m shadow range, and blended splits. The sun direction is unchanged.
Older presentation profiles cannot reduce that minimum range. F6/F9 still restore
their original materials/lighting energy while retaining corrected coverage.
This is bounded coverage, not infinite-distance shadows or a general performance
benchmark; very large cities/custom visual assets taller than their source map
need their own coverage review.

`tests/godot_shadow_camera_probe.gd` freezes the world, changes only the camera,
and compares fixed ground samples in shadow-on/off renders against collider
rays toward the sun. Boundary, occluded and undersized projected samples are
excluded identically for all variants. Furniture bounds can be supplied as
additional occluders. It reports classification changes and fails on configured
limits; the tracked default fixture is entirely invented.

```powershell
& $Godot --fixed-fps 60 --path . --script res://tests/godot_shadow_camera_probe.gd
```

Executed on Godot 4.6.3, Compatibility, RTX 4070, 4096 directional shadow atlas:

| Fixture | Before | Corrected |
| --- | --- | --- |
| Invented 72 m tower, 96 observations | 14 incorrect; 7 changing samples | 0 incorrect; 0 changing |
| Local city, 7 cameras, 1,264 observations / 348 shared samples | 118 incorrect; 93 changing | 0 incorrect; 0 changing |

Local probe inputs/results and paired shadow images:
`work/shadow_camera_probe/regression.json`, `work/shadow_render_fixed/`.
These finite tests do not imply that every shadow edge is pixel-identical.

## Paving coordinates

The former longest-road chord grid could not follow local curb directions.
`tools/paving_uv.py` builds metre-scale arc-length/lateral coordinates on
width-aware road charts. Gentle bends use continuous miter cross-sections;
sharp turns and junctions receive explicit chart boundaries instead of blending
incompatible coordinate frames. Terminal tangents extend without collapsed UVs.
The offline sidewalk is refined to maximum 1.5 m edges, bounded by a triangle
budget; area/height are checked unchanged. Other street geometry, map, furniture
and building assets are preserved. It supports the existing flat, embedded,
identity-transform generator output, not arbitrary bridges or closed road loops.

Build into a new directory:

```powershell
.\.venv\Scripts\python.exe -m tools.repair_city_rendering `
  --city cities\my_finished_city\city.json --output cities\my_repaired_city
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_building_integration_smoke.gd -- --city=res://cities/my_repaired_city/city.json
```

The hashed presentation profile opts into `coordinates: "road_uv"`; legacy
packages retain world mapping. Package validators reject unknown modes.
The hashed repair report records source hashes, area error and UV witnesses.
Godot integration checks actual imported UV witnesses with a 1 cm tolerance
for default mesh compression.

Reno uses four charts and 12,141 sidewalk triangles. The original collision
signature remains
`f885da32ab3c4b9719c95f3767422e3293223ce40d795fae02bc92e9ae78ece9`;
all 50 building colliders and 994 non-target render nodes are unchanged.

Paired street-direction screenshots: `work/paving_before/` and
`work/paving_fixed/`. Reproduce with `tests/godot_paving_capture.gd`,
`--city=res://.../city.json` and `--capture-output=res://work/my_capture`.
These paving pairs share the corrected global shadow configuration; the
shadow probe separately captures the old shadow settings.

193 Python tests pass, including 12 paving/package regression tests.
Godot integration, F6/F9 restoration and the synthetic demo driving check pass.
The repaired Reno package also passes the full reference-loop regression:
705.71 m actual travel, 0.863 m maximum lateral error, all four bridge sections,
zero loop contacts/resets, and zero airborne/off-road frames. Deliberate river
reset and bridge-rail impact checks pass too.
Generated content/probe results are private local artifacts, not framework data.

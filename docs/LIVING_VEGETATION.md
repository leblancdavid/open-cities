# Varied planter vegetation and gentle wind

Selected coverage package: `cities/reno_vegetation_v4/`, based on the approved
`cities/reno_intersections_mapped_v3/`. It corrects the sparse first pass, which
only restyled three existing planters and barely changed the initial driving
view. Rendering, initial-view visibility, full-route and shadow checks pass.
All original packages remain untouched as fallbacks.

## Scenery changes

Three existing planter trees gain different silhouettes and coordinated colours:
rounded, columnar and layered crowns; three restrained green palettes; small
coral, gold and lavender flower clusters within the existing planter boxes.
These are original artist-designed silhouettes, not claims about mapped species.
Sixteen additional compact tree wells extend greenery along visible paved
streets, prioritizing the starting area. There are no downloaded models,
textures or new lighting.

Only foliage and flowers move. Bases, soil, trunks and physics remain static.
Tree crowns move at most **4.5 cm**, flowers at most **1.35 cm**, with a slow
two-frequency breeze and deterministic phase differences. Motion is coherent
within each crown, not vertex-by-vertex noise. Normals follow the bend; culling
margins cover the displacement. Opaque low-poly solids avoid transparency
sorting and alpha-card shimmer.

Positions, rotations, ground footprints and base/soil geometry come from the
existing placement records. The maximum horizontal crown envelope plus wind
fits within the previous canopy's conservative 1.0 × 0.85 m half-extents.
New wells use a 64 cm shallow base, with a conservative 72 cm placement
footprint and trunks reaching its surface. They must fit on actual exported
paving and clear roads, buildings, existing props, water, aprons, bridge/ramp
sections, crossing landings, junction sightlines and reserved walking strips.
Placements are deterministic, separated by at least nine metres, and explicitly
artist-inferred—not mapped trees. No clearance is weakened to fill a quota.
No road, building, water, walking-strip or intersection geometry is modified.

## Common kit and package contract

* `tools/city_vegetation.py` discovers active, reported finish/pedestrian planter
  layers and builds a **new** package, retaining every inherited asset/hash.
* Non-planter furniture is regenerated from its original records, with the same
  original geometry/materials. Old tree-bearing layers are replaced, not stacked;
  planter-only layers are removed from the active layer list.
* `tools/visual_primitives.py` adds capped low-poly ellipsoids with single pole
  vertices, finite attributes and outward faces. No degenerate pole rings.
* `config/vegetation_profile.json` defines the shared silhouette cycle, colours,
  bounded wind, coverage clearances, maximum tree count and triangle budget.
  It contains no city IDs. Disable `coverage.enabled` to only restyle existing
  planters, as in the first pass.
* Each tree exports in local coordinates. This preserves small flower geometry
  under Godot mesh compression; placement is a layer translation.
* `foliage_wind` layer metadata is opt-in and validated in Python/GDScript.
  `game/foliage_wind.gd` applies `game/shaders/foliage_wind.gdshader` only to the
  six named foliage/flower roles. Unrelated meshes/materials never get wind.
* Existing F6/F9 layer comparisons hide and restore the new vegetation without
  duplicating source trees.

```powershell
.\\.venv\\Scripts\\python.exe -m tools.city_vegetation `
  --city cities\\my_finished_city\\city.json --output cities\\my_vegetation_city
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_vegetation_smoke.gd -- --city=res://cities/my_vegetation_city/city.json
```

`--profile` selects another bounded shared profile. Set `wind.amplitude_m` to
zero for still vegetation. No runtime random placement or network access.
Existing outputs and repeated passes are rejected.

The coverage candidate has **19 trees / 9,536 triangles**: three existing
planters plus 16 new tree wells. The first sparse pass had only three trees.
The same core pipeline built `cities/demo_vegetation_v1/` with six existing
planters / 8,368 triangles; the synthetic unit tests also exercise new
coverage placement without real-location selections.

## Verification

* **277 Python tests pass**, including ten vegetation/primitive/coverage tests.
* Every inherited hash, map, architectural override and presentation profile is
  unchanged. Tests compare original planter frames/base triangles and verify
  non-planter furniture against its expected regenerated file byte-for-byte.
* Tests cover deterministic palette/phase/assets, nondegenerate bounded
  silhouettes, closed/outward float32 ellipsoids, metadata bounds and output
  guards.
* Native rendered wind test passes: fixed-time images are byte-identical, while
  changing only wind time changes actual foliage/shadow pixels. Base/trunk
  materials remain standard, only named foliage gets the shader, and F6/F9 work.
* The coverage regression additionally requires at least two **new**, nearby,
  unoccluded trees inside the initial chase-camera view—not just tree assets
  somewhere in the package. **Four pass this check**, and the native render
  confirms visible street greenery in `work/vegetation_motion/initial_chase.png`.
* Final-candidate Godot integration passes with all 50 building colliders, 892 untouched
  source nodes and the original collision signature.
* Full real route passes unchanged: **705.71 m**, **0.863 m** maximum lateral
  error, all four bridge sections, zero airborne/off-road frames, loop contacts
  or resets. Deliberate river-reset and bridge-rail probes pass.
* Both coverage-candidate fixed-time moving-camera shadow probes pass: First Street **1,099**
  observations / **305** shared samples; pedestrian area **907 / 147**;
  **zero errors or camera-dependent samples** in both.
* Synthetic package wind/visibility checks and actual-control drive pass:
  **16.35 m**, grounded, no contact.
* Final real-city driven capture reaches the civic frontage after **298.05 m**,
  with no contact/reset or position writes during driving. Evidence:
  `work/vegetation_driven_v3/`.

`world.set_vegetation_time(seconds, animated=false)` freezes only foliage at an
explicit time. The camera-only shadow harness uses this to avoid confusing
intentional leaf movement with observer-dependent shadow instability. Its
building-only samples exclude both old/new tree bounds and projected shadows,
including maximum wind displacement; thresholds are not loosened.

Native motion and initial driving-view evidence: `work/vegetation_motion/`;
the original three close-up street views remain in `work/vegetation_v3/`.
Coverage shadow results: `work/shadow_vegetation_first_street_v4/`
and `work/shadow_vegetation_pedestrian_v4/`.
The coverage pass is selected locally and remains uncommitted.
Restart an already-running game to load a newly selected
package; selection does not hot-reload an existing world.

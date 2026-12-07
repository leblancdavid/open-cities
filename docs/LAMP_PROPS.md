# Unlit street and wall fixtures

This is a **props-only** capability. No emission, active lights, illumination
coverage, day/night simulation, collision or interior/access claims are added.
The original geometry is shared in `tools/lamp_props.py`, extending the existing
street-furniture and building-life kits rather than creating another owner.

Six visual variants are available:

* Street: post cap, short arm and lantern.
* Building wall: bulkhead, downlight and wall lantern.

`config/lamp_props.json` selects eligible variants and bounded budgets. Street
style is keyed by stable road ID; wall style by source building/door anchor.
New materials retain explicit `Fixture_metal` and `Fixture_lamp` roles in
`config/scenery_materials.json`.

## Explicit offline application

```powershell
.\.venv\Scripts\python.exe -m tools.city_lamp_props `
  --city cities\current\city.json --output cities\fixture_candidate `
  --allow-inferred-props
```

Build from the **currently selected** package. The adapter never selects its own
output. Review and validate it before changing `city.local.json`.

* Street lamps have their own 24 m source-distance grid, independent of the
  bench/bin pattern. Opposite sides are staggered by half a slot.
* Existing lamps and scenery remain untouched. Slots near existing lights, in
  crossings/junction endpoints, bridge approaches, door reservations, buildings,
  water or unsupported sidewalk space are skipped and recorded.
* The whole fixture envelope includes the overhead arm. A 1.8 m walking strip
  and actual exported sidewalk support are required. Graded paving uses its own
  affine triangles; it is not replaced with flat ground or a DEM approximation.
  Ambiguous overlapping support or excessive relief under a pole base is rejected.
  New bases now use the shared whole-footprint qualifier in
  `tools/placement_surfaces.py`, governed by `config/placement_support.json`.
  It clips every intersecting exported triangle to the full 0.32 m square base,
  checks complete coverage, local grade/relief and height discontinuities,
  including small interior holes or folds missed by corner/center probes.
  The bounded local query rejects more than 128 intersecting triangles.
  Each new record includes its base footprint, measured extrema/grade, limits,
  method version and a local geometry fingerprint stable under face ordering,
  winding and unrelated remote expansion. This is not foundation engineering.
* Building placement verifies exact shared low-rise triangles against the opening
  catalog, retains the existing rigid transform and uses solid space beside
  authored doors. It never creates an entrance or covers an opening.
* Other architecture, modified templates, missing paving and unsafe slots remain
  review-required. A successful build does **not** mean every street/building is
  covered. Regular slots are a layout target, not measured night illumination.
* Per-fixture local meshes avoid large-coordinate compression. Hashed reports
  include stable IDs, support, bounds, footprints, variants and skipped reasons.
  Later shared furniture passes reserve their footprints. Inherited bytes,
  map, terrain, collision, reviewed placements and overrides are preserved.
* The default whole-scene scenery-material audit runs on the candidate and
  preserves inherited assignments.

The opt-in scenery batch uses the same additive adapter. It still requires
native and visual review. The standalone command rejects inherited
`lamp_props` unless continuation is requested.

## Street-slot continuation

```powershell
.\.venv\Scripts\python.exe -m tools.city_lamp_props `
  --city cities\current\city.json --output cities\continued_fixtures `
  --allow-inferred-props --extend-existing

# Selected-map loop: separate from initial --street-props, urban or tree passes.
.\.venv\Scripts\python.exe -m tools.city_iterate build `
  --output cities\continued_fixtures --extend-street-props
```

`tools/fixture_continuation.py` validates the frozen recipe, kit geometry,
georeference, source-road prefixes and inherited building/wall associations.
It checks each stable street slot against the shared anchor calculation,
actual hashed backing geometry/bounds, exact layer descriptor and local exported
support. Existing records, variants, geometry, material assignments and walls
are retained; new wall fittings are not generated. Changed origins/directions,
widths/tags, supports, attachments, recipes or kit geometry require review.

Actual exported sidewalk support is still mandatory. In addition to the
existing road-replacement paving and qualified mapped-width sidewalk tiles,
explicitly supplied additive layers with
`kind: "authored_sidewalk_support"` and `reviewed: true` may supply `sidewalk`
material triangles. Unreviewed or unrelated layers are ignored. This contract
does not generate paving or establish surveyed/legal access. It permits additive
support without duplicating or replacing an existing road override.

Only new safe street anchors are appended. Instance and triangle budgets are
cumulative, including triangles decoded from inherited scenes; the recipe cannot
be changed to bypass the budget. Reports are bounded to 16 MiB. Prior report
bytes remain archived, and a new active report preserves inherited rows verbatim.
No available slots means no new package, not duplicate props or quota filling.
Assembly is private/atomic, and detail coverage is refreshed.

The scenery batch runs the same frozen checks automatically when it encounters
a fixture report. Each bulk pass can add at most twelve new street slots. Its
report separates inherited fixtures, additions, blocked slots and slots
deferred by a budget. Rerun the resulting candidate to continue per-pass work.

The selected-map continuation mode does **not** run the unrelated finish
pipeline. Its native verification requires both `fixture_support` and an
additive-mode `fixture_preservation` gate, with matched frozen new-fixture
close-ups. It compares inherited imported geometry/materials/transforms,
building collision and lighting while allowing only the additional instances.
Missing preservation evidence blocks promotion. It never selects automatically.

Legacy reports without this frozen state need explicit migration review.
This is not a general finished-map expansion adapter: generator-owned DEM
expansion still rejects street replacements and the broader fixture-report
contract. All other prop families remain outside this continuation capability.

```powershell
.\.venv\Scripts\python.exe -m tests.export_fixture_continuation --suffix continuation
```

The synthetic continuation retained 11 fixtures and added six street slots.
Actual Godot 4.6.3 iteration verification retained 86 inherited meshes, seven
building colliders and lighting, with native support evidence for all 13 street
bases. Matched new-fixture close-ups were inspected. Evidence is under
`work/fixture_continuation_native_v2/` in the continuation worktree.
The first cold import failed on a missing generated font cache; its failed
receipt/log remain under `work/fixture_continuation_native_v1/`. The explicit
fresh attempt passed without changing the source/candidate package.
The combined continuation/support/fixture/iteration/native/pipeline/handoff
regression ran 92 tests: 91 passed, one Windows symlink-privilege skip.

## Verification

`tools.city_iterate verify` and isolated `tools.map_generator verify` now require
the native `fixture_support` gate whenever a fixture report is present.
`tests/godot_fixture_support_smoke.gd` checks actual imported fixture-base
elevation and paving probes, unlit/no-collision ownership and the expected count
of newly qualified street bases. The exact continuous-footprint checks remain
offline; native probes independently check the imported geometry, not every
possible contact point. Legacy/wall records are retained, not silently upgraded.
Promotion through `city_iterate` requires this gate as well.

```powershell
.\.venv\Scripts\python.exe -m tests.export_graded_fixture_support --suffix support
# Produces synthetic source/candidate packages under cities/, never selects them.
```

The graded fixture passed actual Godot 4.6.3 import/integration, ordinary drive,
frozen captures and native support evidence for 13 street bases plus four
unlit visual-only wall fixtures. Evidence is under
`work/graded_fixture_native_final_v2/` in the terrain-support worktree.
Matched frozen source/candidate close-ups under `work/graded_fixture_visual_v1/`
were inspected. The combined support/fixture/iteration/native/pipeline regression
ran 67 tests: 66 passed, one Windows symlink-privilege skip. The additional
promotion-gate test passed separately.
No selected real-map application was possible without `city.local.json`.

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_lamp_props tests.test_city_lamp_props tests.test_city_finish
.\.venv\Scripts\python.exe -m tests.export_lamp_props_fixture
& $Godot --headless --editor --path . --import
& $Godot --path . --rendering-method gl_compatibility --windowed `
  --resolution 1100x800 --script tests/godot_lamp_props_smoke.gd `
  -- res://cities/fixture_candidate/city.json
```

The native smoke captures all variants and identical before/after city cameras
with runtime processing (including animation clocks) frozen. Images are written
to `work/lamp_props_review/`. Also run the standard building integration and
driving checks against the candidate before selecting it.

# Reusable street wayfinding

**Lettering update:** [Typography](TYPOGRAPHY.md) replaces the early hand-drawn
alphabet with bundled OFL Barlow outlines. The original pass below is preserved;
new generation uses the real font, with no runtime font dependency for 3D signs.

This pass is preserved in `cities/reno_wayfinding_v5/`; the selected local
package adds [map-backed intersections](TRAFFIC_MAP_DATA.md) in
`cities/reno_intersections_mapped_v3/`.
The approved `cities/reno_glazing_v2/` remains untouched as the fallback.

## Visual changes

Four small visual assemblies add local identity without filling the pavements:

* Paired, double-sided street-name blades at the First Street / Sierra and
  First Street / Virginia junctions.
* A **COURT** plaque beside the civic entrance.
* A **PARKING** plaque above the garage's visual portal.

Street-name text derives from mapped names. Abbreviated display labels retain
their full source names and source road IDs in the hashed report. Civic/parking
markers and all sign designs/placements are artist-inferred—not surveyed signs,
legal traffic controls, official logos or drivable-access guidance. The garage
remains blocked by its original collision.

## Shared logic, not city-specific scripts

* `tools/city_wayfinding.py`: derive real flat shared junctions from the whole
  source road graph; find clear paved post locations; derive plaque placement
  from existing generated entrance reports; package a new visual layer per sign.
* `config/wayfinding_profile.json`: bounded lettering size, clearance rules,
  original palette and instance/triangle budgets.
* `tools/sign_lettering.py`: capped uppercase Latin/digit/hyphen outlines.
  The original pass used an artist-drawn alphabet; current generation uses the
  bundled Barlow font. No sign textures or runtime 3D text are needed.
* `tools/visual_primitives.py`: common capped boxes and polygon extrusions, also
  used by the existing furniture kit.
* Shared `tools/city_finish.py` helpers: existing prop footprints and reserved
  walking corridors. `tools/city_pedestrian.py` reuses the same footprint helper,
  and supplies generated entrance positions, dimensions and facade orientation.
* Shared package numeric validation is reused rather than introducing another
  city-specific settings validator. No new runtime rendering path is required.

Real road/building selections stay in ignored, data-only plans. No Reno IDs or
coordinates appear in the shared generators or profile.

Posts must fit on actual exported flat paving and clear roads, buildings, water,
existing props, reserved walking strips and driveway aprons. Display boards are
also checked against roads/buildings. Unsafe junction slots are skipped with a
reason, never forced. Wall mounting keeps marker poles out of the entrance paths.
Paving height is read from the actual mesh, not assumed to be 12 cm; the
synthetic tests deliberately use a different curb height.

Each sign uses local mesh coordinates plus a package layer translation. This
keeps millimetre-scale letter depth accurate under Godot's mesh compression,
rather than quantizing letters across a city-sized batched mesh. Lettering is
oriented for the reader on both faces; the post neck does not obscure the text.

## Reuse

```powershell
.\.venv\Scripts\python.exe -m tools.city_wayfinding `
  --city cities\my_finished_city\city.json --plan my_wayfinding_plan.json `
  --output cities\my_wayfinding_city
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_building_integration_smoke.gd -- --city=res://cities/my_wayfinding_city/city.json
```

`--profile` selects another bounded shared profile. Plans select:

* `junctions`: two source `road_ids`, optional `junction_index` if they share
  multiple junctions, and explicit artist-authored `labels` for **unnamed** roads.
  Existing mapped names cannot be silently overridden.
* `markers`: a source `building_id` and optional artist-authored uppercase label.
  Default labels derive from the mapped amenity or inferred civic/parking program.

Duplicate selections, geometry overrides, existing output directories and repeated
passes are rejected. Unsupported glyphs/long labels fail explicitly rather than
silently inventing or truncating names. The current alphabet is not a universal
Unicode font system; other alphabets require an explicit shared extension.

`examples/wayfinding_plan.json` uses only synthetic demo IDs and explicitly
authored demo street labels. `tests/test_city_wayfinding.py` builds and finishes
a synthetic civic/parking city, adds glazing, then tests this same wayfinding
pipeline without private city data.

## Verification and local evidence

* **250 Python tests pass**, including ten new wayfinding/common-primitive tests.
* All 37 original glyphs checked as closed, outward-oriented float32 solids at
  both the origin and mounting height; mirrored front/back lettering is covered.
* Shared primitive refactor regenerates the approved furniture file
  **byte-for-byte identically**.
* Four assemblies / **4,220 triangles**, within a 30,000 triangle budget.
  Sixteen small material batches; no new textures, fonts, lights or collisions.
* Every inherited asset hash, existing visual override and presentation profile
  is unchanged. F6/F9 hide/restore new signs through the existing layer logic.
* Godot 4.6.3 Compatibility import/render and integration pass on real and
  synthetic packages. All 50 building colliders and 892 non-target nodes remain.
  Original collision signature:
  `f885da32ab3c4b9719c95f3767422e3293223ce40d795fae02bc92e9ae78ece9`.
* Full loop: **705.71 m**, **0.863 m** maximum lateral error, all four bridge
  sections, no loop contacts/resets or airborne/off-road frames. Deliberate
  river reset and bridge-rail probes pass.
* Camera-only shadow probes: **0 incorrect / 0 changing samples** in First
  Street (1,259 observations / 348 shared positions) and the pedestrian area
  (915 observations / 147 shared positions). New sign bounds/shadows are
  excluded consistently from the building-only ground sample comparisons.
* Driven capture after **113.57 m**, no position writes, contact or reset.
  Synthetic actual-control drive: **16.35 m**, grounded, no contact.

Previews: `work/wayfinding_v5/` and `work/wayfinding_oblique_v5/`.
Driven views: `work/wayfinding_driven_v5/`.
Shadow results: `work/shadow_wayfinding_first_street_v5/` and
`work/shadow_wayfinding_pedestrian_v5/`. Package verification records remain
inside `cities/reno_wayfinding_v5/verification/`.

All generated city content stays local/ignored. Existing source attribution and
redistribution restrictions are retained; no new imagery or inference was used.

# Evidence-gated sidewalks on exported DEM ground

This is an **opt-in, visual-only approximation**, not surveyed reconstruction,
legal access, an engineered sidewalk, or a connected walking network.
It adds no collision, crossings, curb ramps, navigation or lights.
The adapter extends the existing street/paving owner, `tools/city_design.py`,
and its existing `sidewalk` material role; it is not a second street system.

## Required evidence and support

* An applied, unconstrained at-grade DEM package with inspectable shared ground.
  Water/bridge/ramp terrain, unknown/custom support and unsupported inherited
  resources require a separate adapter/review.
* Explicit `sidewalk=both`, `left` or `right`, a numeric mapped width for each
  chosen side (`sidewalk:left:width`, `sidewalk:right:width`,
  `sidewalk:both:width` or `sidewalk:width`), and a source-direction binding.
  There is **no default width or sidewalk invented from empty space**.
* Initial supported widths are 1.8–5 m. Missing/ambiguous dimensions,
  separately mapped footways, contradictory tags, restricted access,
  unsupported surfaces, road families or source directions stay review-required.
* Initial road families are residential, living street, service, unclassified,
  tertiary and secondary. Bridges, tunnels, nonzero layers, curved/looped
  centerlines and oversized source geometry are excluded.

Left/right follow the original source-way direction, even when the importer
reverses the generated road. The local frame is `x=east, z=south`.
Mapped sidewalk presence/width are recorded separately from inferred alignment
and shared concrete finish. Alignment uses the existing road width/profile
(which may itself be inferred; see the original map's `width_source`), a 0.35 m
clearance gap and a 0.015 m rendering lift. None are surveyed curb dimensions.

## Placement contract

`config/terrain_sidewalks.json` governs stable 16 m road/side/slot tiles with
10 m endpoint exclusions. A tile is published only at its **entire mapped
width**, on complete exported ground coverage with bounded local grade,
relief and overlapping-height checks. Each rendered triangle follows the
clipped inherited ground plane; no flat-ground or raised-paving DEM guess
replaces actual support.

The new profile has an explicit subdued inferred concrete palette, using the
same shared material/texture family. It does not alter older street-kit defaults
or inherited lighting/materials. The initial overbright prototype remains an
unselected review artifact; its finish was corrected in a new package rather
than by changing the source.

Buildings, actual inherited visual envelopes, entrances, known crossings,
roads, water, paving, props and mapped greenery are reserved. Active
`generation_sources.layout` wins over historical acquisition layouts.
Road reservations include actual imported collision footprints, not just
nominal width buffers, so junction flares cannot be covered accidentally.
No clipping a tile into a narrow sliver, shifting a rejected tile to fill a
quota, inventing a crossing, or filling terminal leftovers is permitted.
Gaps and unsupported features remain explicit review records.

The initial budgets are 512 source-road records, 128 points per road, 1 km
per source road, 512 examined candidates, 128 published tiles and 20,000
triangles. Queries are bounded to 128 supporting triangles per tile. Existing
files, map/collision, origin, terrain, overrides and reviewed placements stay
unchanged. Builds are private/atomic, run scenery-material coverage and refresh
detail coverage. Inherited redistribution approval is reset for the added
inferred geometry; no rights approval is implied. An existing sidewalk report is preserved rather than rebuilt;
automatic continuation and general expansion migration remain unsupported.

Explicit reviewed DEM expansion can now carry a bounded existing sidewalk
report through a hash-checked active-header continuation, preserving every
tile and original descriptor/report binding. It adds **no new sidewalk tiles**.
See [SIDEWALK_EXPANSION_STATE.md](SIDEWALK_EXPANSION_STATE.md) for the supported
standalone/pipeline contract and the still-blocked iteration/fixture roots.

## Offline application

```powershell
.\.venv\Scripts\python.exe -m tools.city_terrain_sidewalks `
  --city cities\current\city.json --output cities\sidewalk_candidate

# Scoped selected-map iteration; does not run unrelated finishing:
.\.venv\Scripts\python.exe -m tools.city_iterate build `
  --output cities\sidewalk_candidate --terrain-sidewalks
```

Alternatively enable `stages.terrain_sidewalks` in an explicit generic-pipeline
profile. It defaults to **false**, including when reading an older profile
without that new key. Old profile files are not rewritten. The stage remains
review-required, including a zero-tile result with actionable missing evidence.

`city_iterate build --scenery-batch` also attempts this adapter before fixture
placement. A zero-tile result is reported but does not install an empty
sidewalk layer or qualify any ground for fixtures. The native sidewalk,
inheritance and fixture checks still apply when their stages produce content.
The same batch can add shared benches and bins beside the clear walking strip.
Their whole bases are tested on the imported paving; reviewed furniture is retained.
The batch also attempts shared street-name posts at connected named road junctions.
It qualifies the rigid base and reserves the sign blades with pedestrian headroom;
it does not infer regulatory signs or a physical sign's surveyed location.

Generated layers have `kind: "terrain_sidewalk_support"` and point to their
hashed active report. The existing street-fixture kit can read only a matching
validated generated-support inventory; a layer name alone is not approval.
Whole-base, walking-space, entrance and fixture-budget checks still apply.
Narrower sidewalks may have no safe fixture slots; widths/clearances are never
relaxed. This does not automatically add lamps or give visual/rights approval.

## Native verification and review

Both isolated `tools.map_generator verify` and the selected-map iteration
verifier require `terrain_sidewalks` evidence for packages containing the report.
`tests/godot_terrain_sidewalks_smoke.gd` checks every imported tile vertex against
indexed actual inherited ground, triangle counts, bounds, semantic material
ownership and absence of new collision/lights.

Selected-map sidewalk iteration additionally requires native
`sidewalk_preservation`: inherited imported geometry/materials/transforms,
building collision and lighting must remain unchanged. Identical frozen
overview/tile cameras support visual review. A zero exit without the expected
structured evidence, or missing native support/preservation gates, cannot
authorize promotion. Never promote without a current receipt and explicit
visual review; the tool never selects a test package automatically.

```powershell
.\.venv\Scripts\python.exe -m tests.export_terrain_sidewalks_fixture `
  --suffix dem_sidewalks
```

This exporter uses invented tagged features and mocked DEM/provider inputs,
not a real acquisition or selected-map application. The initial actual
Godot 4.6.3 isolated run checked 12 tiles / 1,440 imported vertices and passed
ordinary import/integration/drive/capture gates. Evidence is under
`work/terrain_sidewalks_native_v1/` in the terrain-sidewalks worktree.
The corrected-palette package also passed the actual iteration verifier under
`work/terrain_sidewalks_iteration_native_v2/`, retaining nine imported meshes,
one building collider and lighting while adding the 12 visual tiles. Matched
frozen baseline/candidate tile views were inspected. Initial cold-font-cache
bootstrap errors are retained under `work/terrain_sidewalks_iteration_bootstrap/`;
the subsequent strict verification import passed.
The existing shared fixture kit also placed seven safe unlit street props on
this generated support, retaining walking/base clearance checks and passing
actual native fixture/sidewalk/import/integration/drive checks. Its preview is
`cities/terrain_sidewalks_fixture_kit_preview_v2`, unselected.
The final isolated receipt under `work/terrain_sidewalks_fixture_kit_native_release_v4/`
was checked fresh against the final framework/engine/package identity.
The broader regression ran 97 tests (96 passed, one Windows symlink-privilege
skip). After the finish/clearance changes, the focused sidewalk/urban-surface/
street-design suite passed 30 tests; the redistribution-approval regression
also passed separately.
No selected real map was available (`city.local.json` absent).

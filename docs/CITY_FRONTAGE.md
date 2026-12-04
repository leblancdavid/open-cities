# Entrance and storefront variety

This pass is preserved in `cities/reno_frontage_v3/`; the selected package now
includes [building identity](CITY_IDENTITY.md) and
[civic/parking contrast](CIVIC_PARKING.md) in `cities/reno_civic_parking_v2/`. The approved
`cities/reno_render_fixed_v1/` remains intact as the fallback. Generated assets,
package-specific selections and screenshots stay ignored by Git.

## This pass

Five reusable designed shells receive four original frontage treatments:
green/cream retail awnings, burgundy gallery fronts, blue-grey office lobbies,
and ochre retail awnings. Street-facing edges are chosen from source geometry;
courtyard/party walls are not deliberately turned into shops.

* Broader ground-floor glazing and shallow inset entrances.
* Double-door divisions, transoms, pull handles, kick plates and thresholds.
* Fine window mullions and restrained gallery display rails.
* Alternating striped fabric canopies or entrance-only metal canopies.
* Simple geometric fascia motifs, with no real businesses, names or logos.

The five main shells remain closed, single connected solids. Detail assemblies
are capped shallow primitives, batched by palette into a visual-only layer.
Canopies have no posts blocking the pavement. Detail boxes intersecting other
buildings, carriageways or mapped water are rejected. Added detail is bounded
to 30,000 triangles per pass; this package uses **15,444** in 14 palette batches.

This is visual entrance design, **not traversable doors, interiors, surveyed
accessibility or a pedestrian navigation guarantee**. The original Masonic
shell is retained, as are source footprints/heights, all road/paving geometry,
furniture placement and collision. Corrected shadows and curb-local paving remain.
Upper-floor layouts/palettes are retained rather than randomized.

## Reuse

```powershell
.\.venv\Scripts\python.exe -m tools.city_frontage `
  --city cities\my_repaired_city\city.json `
  --output cities\my_frontage_city --allow-private-design
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_building_integration_smoke.gd -- --city=res://cities/my_frontage_city/city.json
```

`config/frontage_styles.json` holds reusable palettes and canopy profiles.
`tools/city_frontage.py` consumes existing building `design.json` reports,
not city IDs in shared source. Buildings without a supported reusable shell
report are preserved. Output must be separate/new; repeated frontage passes
are rejected. A package-local hashed `frontage/report.json` records choices,
and per-building reports record the shell configuration and detail boxes.
The existing data-only `visual_layers` contract loads the kit; no new runtime
code, scripts in packages, textures, imagery service or inference is needed.

F6 still compares all designed content against the source blockout.
F9 hides additive kit/furniture and surface finishes while retaining the
current architectural shells, including their new ground-floor openings.
It is not a byte-for-byte comparison with the fallback package.

## Checks and evidence

* **203 Python tests pass**, including ten frontage safety/package tests.
* Godot 4.6.3 Compatibility import/render and package integration pass.
* All 50 building colliders / 994 non-target render nodes remain unchanged.
* Original collision signature:
  `f885da32ab3c4b9719c95f3767422e3293223ce40d795fae02bc92e9ae78ece9`.
* Full driving loop: 705.71 m actual travel, 0.863 m maximum lateral error,
  all four bridge sections, zero loop contacts/resets or airborne/off-road
  frames. Deliberate water-reset and bridge-rail probes pass.
* Fixed-ground moving-camera probe: **0 incorrect / 0 changing samples**
  across 1,264 observations, with 348 shared sample positions.
* A separately generated synthetic frontage package passes Godot integration
  and actual throttle/steering driving (16.35 m, grounded, no contact).
* Local rendered street/entrance views: `work/frontage_v3/`; comparison street
  views before this pass: `work/paving_fixed/`.
* Driven chase captures: `work/frontage_driven_v3/`, after 35.03 m of actual
  throttle/steering travel with no position writes, contact or reset. Reproduce
  with `tests/godot_frontage_capture.gd` and `--capture-output=res://work/...`.

All frontage details are artist-inferred, not observed architecture. Original
OSM/imagery attribution and private-package restrictions are retained. No
redistribution approval is implied.

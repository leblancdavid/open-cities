# Building-life detail layer

The locally selected `cities/reno_building_life_v3/` builds on
`cities/reno_far_side_signals_v5/`. Earlier packages remain untouched.

## This pass

Nine existing designed buildings receive **6,904 additive triangles**:

* 124 partially lowered window shades, with two restrained colours and different
  drop lengths. Placement is deterministic, capped at six per wall / 24 per
  building, and fits inside the existing recessed panes.
* Three entrance kits for the recent historic retail, office and apartment
  designs: transoms, mullions, paired door pulls, thresholds and canopies.
  Existing completed frontage kits are not duplicated.
* Six wall-mounted lamp housings with warm-coloured faces. These are geometry,
  not additional runtime lights.
* Generic **MARKET**, **OFFICES** and **RESIDENCES** labels. No real businesses,
  brands or addresses are fabricated. Retail lettering has a dark backing
  ahead of the striped valance; all text reads correctly from outside.
* Eight low rooftop equipment housings with grille strokes. They sit inside
  existing recessed roofs, at least one metre inside the source footprint and
  below its maximum height. No equipment is added to flat-roof legacy shells.

Civic and parking programmes are excluded. No new photographs, textures,
network calls, runtime generation or inference are used. All details are
artist-inferred, not surveyed. This does not add interiors, usable doors,
accessibility guarantees, paving or new collision.

## Reuse

`tools/city_building_details.py` consumes reusable building design reports and
emits a separate palette-batched `building_details/details.gltf` visual layer.
It does not regenerate or edit any source shells. Placements intersecting other
building footprints, roads or mapped water are rejected. There are no canopy
posts on the sidewalk. Output must be new/separate; repeated passes are rejected.

For a synthetic example, first generate the public architecture fixture:

```powershell
.\.venv\Scripts\python.exe -m tools.city_design `
  --city examples\demo_city\city.json `
  --plan examples\architecture_variety_plan.json `
  --output cities\my_architecture_demo --allow-private-design
.\.venv\Scripts\python.exe -m tools.city_building_details `
  --city cities\my_architecture_demo\city.json `
  --output cities\my_building_life_demo --allow-private-design
```

Import packages in Godot before running. N cycles existing building inspection
views; F9 hides additive finish/details while retaining the designed shells.
F6 compares all replacements to the original blockout, not the previous package.

## Additive window-shade extension

The existing kit also supports an explicit **shade-only** extension:

```powershell
.\.venv\Scripts\python.exe -m tools.city_building_details `
  --city cities\current\city.json --output cities\shade_candidate `
  --extend-window-shades --allow-private-design
```

This is not a replay of the original building-life pass. It verifies the actual
shared shell's indexed triangles against its archived design recipe and emits
only shades and their bottom rails. Original files, overrides, ground-floor
panes, doors, terrain, collision and previous details remain unchanged. Previously
detailed buildings are conservatively excluded; changed shells, unsupported
programmes and low-rise templates receive explicit skip reasons.

New layers reuse each verified shell's existing rigid support transform. Each
shade/rail records a stable source-and-opening anchor, inferred basis, kit version,
support translation and conservative bounds. Selection is independent of feature
processing order; unchanged inherited placements are protected during expansion.
The six-per-wall / 24-per-building limits remain, with a **cumulative
10,000-triangle** extension budget. There is no inferred occupancy, modeled room,
additional light, animation or gameplay collision.

`config/prop_kits.json` registers the existing `building_life` owner. Materials
retain the shared canvas/painted-metal semantic roles, and the default whole-scene
scenery-material audit finishes new surfaces while retaining inherited selections.
This is an explicit offline adapter; automatic pipeline placement is still
review-required. Import, review and drive-test a new candidate before selecting it.

Synthetic regression coverage is in `tests/test_window_shade_extension.py`:
deterministic anchors, rotated geometry, upper-pane bounds, shifted rigid support,
feature reordering, expansion, material coverage, preservation and custom-shell
rejection.

## Original pass verification

* 306 Python tests pass, including nine detail-layer tests covering deterministic
  placement, bounds, obstacles, lettering orientation/depth, closed outward box
  winding, unchanged inherited assets and package/repeat safeguards.
* Final Godot integration and full driving-loop checks pass.
* All 116 inherited package assets remain byte-identical, including existing
  buildings, road/paving meshes, vegetation and far-side traffic signals.
* All 50 building colliders remain; collision signature:
  `f885da32ab3c4b9719c95f3767422e3293223ce40d795fae02bc92e9ae78ece9`.
* 705.71 m actual loop travel; maximum lateral error 0.863 m; all four bridge
  sections; zero airborne/off-road frames and no loop failures.
* The generated synthetic detail package also passes Godot integration.

Local comparisons and logs: `work/building_life_v1/`. Final integration/route
records: `cities/reno_building_life_v3/verification/`. Original attribution and
private-package redistribution restrictions remain in force.

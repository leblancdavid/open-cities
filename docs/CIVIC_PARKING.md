# Civic and parking-building contrast

This pass is preserved in `cities/reno_civic_parking_v2/`; the selected package
adds [pedestrian connections](PEDESTRIAN_CONTINUITY.md) in `cities/reno_pedestrian_v2/`.
`cities/reno_identity_v1/` remains untouched as the fallback. This pass replaces
two more blank blockouts, without changing the driving map.

## Visual treatment

* **Civic stone:** spaced vertical windows, continuous piers, a heavier cornice,
  capped parapet and centred entrance surround. Glazed double-door divisions,
  a transom and paired handles distinguish the entrance from the windows.
* **Parking concrete:** broad horizontal dark recesses, concrete deck bands,
  a wide vehicle-entry recess and an original geometric **P** marker.

The mapped source buildings are the State of Nevada Second Judicial District
Court and Parking Gallery. Designs, entrances and depicted floor arrangements
are **artist-inferred, not photographed or surveyed**. Both source heights are
the existing inferred **9 m defaults**, which are retained rather than treated
as verified measurements. Both original concave footprint outlines are preserved.

These are closed visual shells. The garage's open-looking bays and vehicle
portal are **not real openings, interiors or drivable entrances**. No collision,
road surface, sidewalk, furniture placement, pedestrian route or gameplay action
is added. Existing Masonic/frontage/tower assets and finish profile remain
byte-identical to the fallback.

## Reuse

`config/architecture_styles.json` adds `civic_stone` and `parking_concrete`.
`tools/regularized_building.py` implements bounded civic/parking facade programs:

* Civic entrance placement remains centred with odd or even bay counts.
* Portal surrounds and door details are integrated into the same closed shell.
* The parking profile allows wide, shallow opaque bays rather than glass-like
  residential windows; wider openings remain disallowed on legacy profiles.
* Storey bands can repeat every floor and use a bounded explicit belt height.
  Unspecified belt height retains the original profiles' geometry.

`tools/city_design.py` optionally accepts a building selection's `front_edge`
index for deliberate entrance placement instead of the nearest-road heuristic.
The selected civic entrance side is artist-authored, not a real entrance claim.
No city IDs appear in shared styles or generator code.

Fully synthetic example:

```powershell
.\.venv\Scripts\python.exe -m tools.city_design `
  --city examples\demo_city\city.json --plan examples\civic_parking_plan.json `
  --output cities\my_program_demo --allow-private-design
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_building_integration_smoke.gd -- --city=res://cities/my_program_demo/city.json
```

Existing destinations are rejected. Generated cities, real selections, reports,
camera probes and screenshots remain ignored; original source attribution and
redistribution restrictions remain in each package.

## Executed checks

* **218 Python tests pass**, including eight new civic/parking tests.
* Godot 4.6.3 Compatibility import/render, package integration and F6/F9 checks pass.
* Both models are single, consistently oriented, closed solids without duplicate,
  degenerate or nonmanifold faces. Civic: **32,140** triangles within a 40,000
  budget; parking: **12,026** within a 30,000 budget.
* All 50 building colliders remain. Original collision signature:
  `f885da32ab3c4b9719c95f3767422e3293223ce40d795fae02bc92e9ae78ece9`.
* 892 non-target source render nodes are unchanged. The 66 additional source
  wall/roof nodes are intentionally replaced by the two models.
* Full loop: **705.71 m** travel, **0.863 m** maximum lateral error, all four
  bridge sections, no loop contacts/resets or airborne/off-road frames.
  Deliberate river-reset and bridge-rail probes pass.
* Existing First Street shadow probe: **0 incorrect / 0 changing samples**
  over 1,264 observations, with 348 shared positions.
* Additional seven-camera probe around the new buildings: **0 incorrect /
  0 changing samples** over 1,007 observations, with 168 shared positions.
  Sample preparation excludes original building boundaries, water, paving edges,
  furniture footprints/shadows and camera occluders consistently.
* Synthetic program package passes Godot integration and **16.35 m** of real
  throttle/steering driving, grounded and without contact.

## Local evidence

* `work/civic_parking_v2/`: civic/parking entry and context views.
* `work/civic_parking_before/`: matching cameras in the fallback package.
* `work/parking_driven_v2/`: after **113.57 m** of actual driving.
* `work/civic_driven_v2/`: after **311.52 m** of actual driving.
* Both driven captures have no position writes, contact or resets.
* `work/shadow_civic_parking_v2/`: First Street shadow regression.
* `work/shadow_new_buildings_v2/`: new-area shadow regression.
* `cities/reno_civic_parking_v2/verification/`: integration and full-loop records.

`tests/godot_identity_capture.gd` accepts `--identity-building=<package building id>`
to drive toward a chosen designed building, with optional `--capture-distance=36`
for an off-route facade such as this garage. Driving still uses only the verified
reference loop and actual car controls. Default proximity remains 18 m.

`tests/godot_paving_capture.gd` accepts `--capture-views=res://...json` containing
a data-only camera array for identical before/after framing across packages.
These capture settings do not change normal gameplay or cameras.

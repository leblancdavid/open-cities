# Parked cars and varied park trees

Selected local candidate: `cities/reno_occupied_scenery_v3/`, built from
`cities/reno_landscape_preview_v2/`. River shading, the distant backdrop,
typography, architecture and street planting are retained.

## Visible changes

* **Five parked cars in two mapped lots**, using existing pairs of stall stripes.
  Four fit the southern lot and one fits the eastern lot. Other lots are left
  empty rather than inventing stalls or access. Paint colours, modest horizontal
  size differences and alternating front/rear orientations add variation.
* The full original compact-car kit is reused from `game/car_visual.gd`, not a
  second approximation. Offline export batches all five cars into **16 material
  meshes / 9,690 triangles**. There are no runtime car scripts or lights.
* **22 existing park/woodland trees** are replaced, not doubled: round,
  columnar and layered crowns, three green palettes and bounded anchor offsets.
  Street planters and their existing wind are unchanged.
* Parking/plaza/grass surfaces and stripe triangles match the previous scenery
  exactly. The replacement scenery has **4,210 triangles**, versus 2,858 before.

The overall increase is 11,042 triangles. All positions, species-like silhouettes
and occupancy are artist-inferred, not observed vehicles, surveyed planting or a
public-access claim. The cars are **static visual props with no collision**:
they are not traffic, drivable vehicles or parking gameplay.

## Placement and preservation

Vehicles must fit a whole approved striped stall, retain the inherited scenery
clearances and fit a conservative full-car envelope including mirrors. Placement
is sparse, capped at four cars per lot, with empty stalls and existing row
spacing retained. Roads, buildings, existing paving/entrances, water, bridge
approaches and inherited props remain excluded by the scenery safe-land mask.
Driveway access is **not verified**.

Tree crowns, not just trunks, must fit inside the corresponding approved
park/woodland polygon and inherited safe land. Offsets are deterministic.
Unsuitable candidates are skipped without weakening clearances. Full tree/car
footprints are reserved for later furniture-generation passes.

Every one of the **150 inherited hashed files** is copied unchanged, including
the archived previous scenery. Only the active scenery-layer reference changes;
the old trees are not left visible underneath. Cars form one new visual layer.
F6/F9 hide/restore both layers without changing collision.

## Reusable generation

```powershell
.\.venv\Scripts\python.exe -m tools.city_occupancy `
  --city cities\my_reviewed_scenery_city\city.json `
  --output cities\my_occupied_scenery_preview --godot $Godot
```

The input must have the original reviewed scenery layer. `--max-cars` accepts
1–32, default 18; the budget is a cap, not a placement quota. Outputs must be
new and separate. Repeated occupancy passes are rejected.

`tools/export_parked_cars.gd` runs only during offline generation. It creates the
shared car kit, merges transformed vertices by material and exports a data-only
GLB. `tools/city_occupancy.py` canonicalizes unused GLB alignment padding without
changing referenced vertex/index bytes. Placement and generated geometry are
deterministic; gameplay performs no generation, downloads or inference.

## Checks and captures

* All **339 Python tests** pass. Nine occupancy tests cover full envelopes,
  existing stripe pairs, non-parking exclusions, holes, budgets, deterministic
  tree placement, finite geometry, output guards, package preservation, layer
  replacement, future prop reservations and GLB padding.
* Native Godot import, scenery, building integration and occupancy checks pass:
  all 50 building colliders and the original collision signature are retained.
* Actual imported cars retain all **1,938 triangles per car**, fit the material
  mesh budget and have wheel bottoms at the parking-surface height.
* Full steering/throttle route: **705.71 m**, maximum lateral error **0.863 m**,
  all four bridge sections, zero airborne/off-road frames; river reset and
  bridge-rail impact checks pass.
* Matched-camera before/after captures: `work/reno_occupancy_capture_v2/`.
  The comparison changes only the old/new scenery and parked-car layers.

```powershell
& $Godot --path . --script res://tests/godot_occupancy_smoke.gd -- `
  --city=res://cities/reno_occupied_scenery_v3/city.json `
  --capture-output=res://work/my_occupancy_capture
```

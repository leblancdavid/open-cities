# Surface, daylight and street-furniture finish

Current local package: `cities/reno_wayfinding_v5/`, adding
[street wayfinding](STREET_WAYFINDING.md),
[architectural glazing](ARCHITECTURAL_GLAZING.md),
[pedestrian continuity](PEDESTRIAN_CONTINUITY.md),
[civic and parking contrast](CIVIC_PARKING.md),
[building identity](CITY_IDENTITY.md) and
[entrance/storefront variety](CITY_FRONTAGE.md) on top of `cities/reno_render_fixed_v1/`, with the
[shadow/paving repairs](RENDERING_REPAIRS.md). `cities/reno_finish_v2/` and the earlier
`cities/reno_streets_v1/` is preserved. Generated geometry, settings, placement
records and screenshots remain ignored; the framework contains only reusable
code, profiles and synthetic tests.

## What changed

* Lower direct/ambient daylight energy reduces the previous washed-out surfaces.
  The sun direction is unchanged; the original driving geometry stays intact.
* Asphalt has restrained world-space tonal variation and filtered fine grain.
* Concrete has road-aligned slab joints and slight variation. Distant joints/
  grain fade to avoid a noisy grid or moiré. Curbs retain a distinct pale finish.
* No photo textures, downloaded models, inference, displacement or arbitrary
  runtime geometry generation.
* An original kit adds **3 streetlights, 5 benches, 1 tree planter and 1 bin**.
  All ten instances are batched into **six material meshes / 1,632 triangles**.
  Assemblies use regular capped primitives, not noisy reconstructed surfaces.
* Lamp heads are daytime decoration, not extra point lights or a night system.
* Existing map, road, building and Masonic assets remain byte-identical.

## Placement and scope

`tools/city_finish.py` reads the **actual exported sidewalk mesh**, rather than
assuming all grass beside a road is valid paving. Deterministic curbside slots
are checked using full ground footprints, not only anchor points.

The configured minimum clearance is **0.65 m from roads/buildings** and **1 m
from water**. Junctions and inferred crossing approaches are excluded. Separate
**1.8 m local walking strips** are reserved; every accepted slot also checks that
the adjacent walking band lies on paving. Cramped candidates are skipped, not
forced into gaps. Spacing and instance budgets are bounded.

This is **not** an accessibility audit, navigation mesh or continuous pedestrian
route guarantee. Foliage is above head height; placement checks apply to ground
footprints. Furniture is visual-only, with no added driving collision.
No positions, species, furniture styles or materials are claimed to be surveyed.
Existing OSM / imagery provenance and restrictions remain in the package.

## Controls and visual checks

* **F6**: raw source blockout / all designed visuals, including lighting/materials.
* **F9**: previous architecture/street pass / this finish only. Buildings and
  road layout remain visible while furniture, finishes and daylight change.
* **F7 / F8**: current street view / next clear street view.

Paired local captures: `work/city_finish_capture/`. The `*_previous_pass.png`
and `*_finished.png` images have identical camera/car poses and building geometry.
The chase pair is captured after **35.03 m** of steering/throttle driving with
no position writes, contacts or resets. The controls panel is hidden only during
captures; credits remain visible.

## Reuse in another city

Shared source:

* `config/city_finish.json`: daytime palette/materials, kit pattern and clearance
  budgets. No Reno IDs or private asset paths.
* `game/shaders/urban_surface.gdshader`: compatible spatial surface shader.
* `tools/city_finish.py`: geometry extraction, placement, original kit construction
  and packaging.
* Optional hashed package fields: `presentation` (JSON profile) and
  `visual_layers` (additive glTF/GLB data, never scripts/collision).

Generate from an **un-finished designed package**, into a new destination:

```powershell
.\.venv\Scripts\python.exe -m tools.city_finish `
  --city cities\my_designed_city\city.json `
  --output cities\my_finished_city --allow-private-finish

.\.venv\Scripts\python.exe -m tools.city_package validate cities\my_finished_city\city.json
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_building_integration_smoke.gd -- --city=res://cities/my_finished_city/city.json
```

For a fully synthetic example, first build `examples/design_plan.json` against
`examples/demo_city/city.json` using `tools.city_design`, then finish that output.
The example reserves enough frontage paving for the local walking strips.

Select only after checks/review. Existing destinations and already-finished
sources are rejected, preventing accidental overwrite or doubled street props.
An area with no safe placement fails explicitly.

The current adapter expects the generator's **embedded, identity-transform
glTF**, a hashed street design report and flat exported `sidewalk` mesh.
Bridges/ramps and unsupported formats are deliberately not guessed.
Future kits can extend the reusable geometry/placement system without modifying
the source map or gameplay physics.

### Optional package contract additions

`presentation` references a hashed JSON file with `schema_version: 1`, bounded
`lighting`, and `materials` keyed by replacement mesh role (`asphalt`, `sidewalk`,
`curb` in this profile). Each material chooses an allowed kind, RGB color and
bounded variation/joint settings. `paving_axis` is a nonzero two-component
direction computed from the longest decorated road (legacy world mapping).
The optional `coordinates: "road_uv"` selects offline metre-scale, curb-local
UVs instead; runtime rejects that mode if the mesh has no UV attribute.
The renderer uses a fixed
framework shader—not city-supplied executable shader code.

`visual_layers` is an optional array of `{scene, attribution, translation}`.
Both asset paths must be package-local and hashed; translation defaults to zero.
All additive scenes are checked in-engine for forbidden collision objects.
Old packages without either field retain their previous appearance.

## Executed verification

* **181 Python tests pass**, including **12** new finish/placement/portability
  tests using synthetic data.
* Godot 4.6.3 Compatibility rendering and shader compilation pass.
* In-engine checks verify cached materials, profile lighting, additive geometry,
  F6 baseline restoration and F9 finish-only comparison.
* Original collision signature and all **50** building colliders remain.
  **994** non-target render nodes retain their original state.
* Full **712.81 m** reference loop: **705.71 m** actual travel, **0.863 m** max
  error, no loop contacts/resets or airborne/off-road frames. Water reset and
  bridge-rail probes still pass.
* Source geometry hashes and placement clearances are preserved/recorded.
  New records are local under `cities/reno_finish_v2/verification/`.
* An isolated framework checkout without private city data passes its Python
  suite (optional Reno checks skip), Godot import and the synthetic map drive.

This is a bounded prototype finish, not a citywide performance benchmark.
Generated packages remain private; no redistribution approval is implied.

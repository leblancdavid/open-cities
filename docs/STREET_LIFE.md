# Storefront displays and selective street wear

Original scenery candidate: `cities/reno_street_life_v2/`, based on
`cities/reno_occupied_scenery_v3/`. Earlier packages remain unchanged.

## Visible changes

* **16 display windows across four retail/gallery buildings**, prioritized near
  the driving start. Books and shelves, ceramic silhouettes and original geometric
  prints add character without brands, invented business names or full interiors.
* **Eight utility covers, 12 drain grates, eight asphalt repairs and 40 short
  curb-edge dirt strips**. Placement prioritizes the starting area, with finite
  budgets rather than blanket noise across every surface.
* **4,768 added triangles**, using a small shared palette. No new textures,
  shaders, runtime lights, transparency, collision or gameplay scripts.

Existing architectural glazing is opaque. These are **shallow opaque display
vignettes**, not objects hidden behind that glass and not modeled rooms.
They fit within the existing lower window recesses, retain a glass border and
leave doors, central mullions and transoms exposed. Lobby/residential windows
and unsupported shallow openings are skipped.

## Placement and preservation

Street details must fit fully on the actual exported flat asphalt, with clearance
from white/yellow markings, crossings, junctions, elevated road/bridge approaches,
buildings, water and inherited props. Sidewalks, curbs and entrance paving are
not eligible street-detail surfaces. Existing markings and road geometry are
never cut or regenerated. Grates/utility covers are decorative graphics, not
working drainage or physical holes.

All detail positions, utility functions, wear and displays are artist-inferred,
not surveyed infrastructure or observed merchandise. No network, photographs
or inference are used. There is no new business/accessibility/access claim.
The visual surface offsets do not introduce driving bumps.

All **157 inherited hashed assets** are copied byte-identically. All existing active
layers and visual overrides are retained; only additive layers are appended.
Display geometry is building-local and street details are grouped into local
40 m cells to preserve small features through Godot mesh compression.
F6/F9 hide and restore the additions through the existing layer controls.

## Reusable generation

```powershell
.\.venv\Scripts\python.exe -m tools.city_street_life `
  --city cities\my_finished_city\city.json --output cities\my_street_life_preview
```

Input requires reusable retail/gallery design reports and the generated finished
street mesh. It must offer both eligible display panes and safe street-detail
space. Already-detailed sources and existing/nested outputs are rejected.
The tool never changes the saved selection during generation.

### Additive storefront scenery

The shared kit also supports shallow plant-window silhouettes. These are
opaque decorative vignettes, not living/animated vegetation, observed shops or
modeled interiors. Books, ceramics and geometric prints remain available.
`config/prop_kits.json` owns the extension theme list and kit version.

For a package with existing street life and additional authored shop templates:

```powershell
.\.venv\Scripts\python.exe -m tools.city_street_life `
  --city cities\my_expanded_finished_city\city.json `
  --output cities\my_additional_displays --extend-displays
```

This appends displays on eligible **undecorated** template buildings only. It
preserves inherited files, overrides, display records and street-detail records,
and never repeats road wear. A new cumulative report references its predecessor.
There is no saved-selection change. Automatic pipeline extension is restricted
to newly generated building IDs; the standalone command considers all eligible
undecorated templates. Entire buildings with existing displays are skipped rather
than silently infilling or replacing reviewed panes.

New extension records use stable feature/opening identities and themes,
whole-object envelopes, support elevations and kit version 2. Furniture, other
buildings, roads/water and existing display footprints are reserved. At most four
buildings and four windows per building are added per extension, with an
18,000-triangle **cumulative** street-life budget. No fit means no output; budgets
and exclusions are never relaxed. Version-1 inherited geometry stays unchanged.

Validated extension candidate: `cities/reno_storefront_scenery_v1/`, based on
`cities/reno_shared_building_finish_v1/`. It adds nine displays across three
previously undecorated template shops (three plant vignettes), for 3,456 new
triangles. All 274 inherited assets and all 68 street-wear records are retained;
the cumulative display count is 25. It is not selected automatically.
Native evidence is in `work/storefront_scenery_capture_v1/` and
`work/storefront_scenery_runtime_v1.log`; integration and the 705.71 m driving
loop pass. The Python suite currently has 377 passing tests.

## Verification

* **346 Python tests pass**, including seven synthetic street-life tests:
  pane/depth bounds, finite outward geometry, unsupported-use and obstacle
  exclusions, whole-footprint masks, markings, spacing, budgets, determinism,
  preserved assets/layers and future prop reservations.
* Native Godot import and integration pass with all 50 building colliders and
  the original collision signature retained.
* Native Compatibility-renderer before/after captures confirm visibility from
  the normal starting camera, and that the display,
  cover, grate and repair geometry actually changes rendered pixels. F6/F9,
  absence of added collision/lights and the exact imported triangle count pass.
  Vegetation, river and signal clocks are frozen for comparisons.
* Full steering/throttle loop: **705.71 m**, maximum lateral error **0.863 m**,
  all four bridge sections, zero airborne/off-road frames. River reset and
  bridge-rail impact checks pass.

Renders: `work/reno_street_life_capture_v2/`.
Integration: `work/reno_street_life_integration_v2.log`.

```powershell
& $Godot --path . --script res://tests/godot_street_life_smoke.gd -- `
  --city=res://cities/reno_street_life_v2/city.json `
  --capture-output=res://work/my_street_life_capture
```

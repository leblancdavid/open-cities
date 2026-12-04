# Entrance grounding and low riverfront landscaping

Local package: `cities/reno_riverfront_grounding_v4/`, based on
`cities/reno_building_life_v3/`. The previous package remains untouched.

## Visible changes

* Three paved entrance approaches and landings connect the recent office,
  apartment and historic-retail designs to their facing streets.
* About **758.4 m²** of additional sidewalk/approach paving, using the existing
  curb-local concrete finish. Old paving is unioned, not covered by a second
  coplanar surface. Existing garage aprons remain excluded.
* **64 low riverbank clusters:** 17 grass tufts, 22 shrubs and 25 stone groups.
  Connected ground-cover strips tie these together across about **3,094 m²** of
  eligible flat bank land. Grass remains under one metre high.
* Optional seating was checked, but **no benches** fit the clear paved space.
  Nothing was forced onto bare ground, walking routes or bridge approaches.

The bank mask follows existing mapped water and flat land; it does not claim
real park boundaries, public access, observed species or surveyed terrain.
Planting stays outside water, roads, buildings, bridge/ramp exclusion zones,
junction sightlines, existing props and reserved walking space. Full conservative
cluster envelopes are checked, not only anchor points. The ground-cover strips
use the same clipped safe-land mask.

Source terrain, river/bridge elevations, road and driveway geometry, markings,
architecture, traffic controls and collision are unchanged. No new river path,
usable interior, pedestrian navigation mesh or accessibility guarantee is added.
All designs are artist-inferred; no imagery, network or inference is used.

## Reusable implementation

`tools/city_riverfront.py` consumes a data-only, package-local plan:

* Existing building and facing-road IDs, approach widths and landing dimensions.
* Selected source roads for flat sidewalk sections.
* A local X/Z review box, bank width (2–12 m), spacing (3–12 m) and cluster
  budget (1–96). The current local plan selects 64.
* Optional fixed-camera capture views.

```powershell
.\.venv\Scripts\python.exe -m tools.city_riverfront `
  --city cities\my_finished_city\city.json `
  --plan work\my_riverfront_plan.json `
  --output cities\my_riverfront_city --allow-private-design
```

The source must contain mapped water, reusable designed entrances, a finished
street override and flat exported paving. Geometry overrides, duplicate building
connections, repeat passes and existing/nonseparate outputs are rejected.

The tool reuses `tools/city_pedestrian.py`, `tools/paving_uv.py` and the original
furniture/solid kits. Pedestrian geometry now optionally excludes protected
ground such as inherited aprons. Shared placement helpers reserve new approaches
and bank-cluster/seating footprints in later passes.

All inherited assets remain archived byte-identically. Only the active street
override points to a new mesh; only sidewalk/curb geometry is rebuilt.
Landscaping is a separate palette-batched visual layer. Paving uses **34,510**
triangles; landscape geometry uses **14,362**, within its 40,000 budget.

## Checks and local review

* **318 Python tests pass**, including 12 synthetic riverfront tests: preserved
  assets/road arrays, path connectivity, protected aprons, deterministic placement,
  full footprints, water/bridge/slope exclusions, capped outward solids, optional
  seating, later-tool reservations and compatibility with shared UV repair.
* Godot integration passes: all 50 building colliders and 852 non-target source
  meshes retained; no new collision; material and visual-comparison checks pass.
* Full steering/throttle loop passes: 705.71 m actual travel, maximum lateral
  error 0.863 m, all four bridge sections, zero airborne/off-road frames.
* All 119 inherited assets remain byte-identical. Asphalt, lane/crossing markings
  and driveway triangle arrays match the fallback exactly. The report's tiny
  residual apron/paving intersection is below 0.0001 m² (float32 boundary noise),
  not a refilled driveway.

Local plan, fixed-camera before/after renders, preservation checks and comparison
sheet: `work/riverfront_grounding_v1/`. Package integration/route records:
`cities/reno_riverfront_grounding_v4/verification/`.

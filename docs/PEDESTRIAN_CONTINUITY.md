# Reusable pedestrian connections

This pass is preserved in `cities/reno_pedestrian_v2/`; the selected package now
adds [architectural glazing](ARCHITECTURAL_GLAZING.md) in `cities/reno_glazing_v2/`.
The approved `cities/reno_civic_parking_v2/` remains untouched as the fallback.

## Visible changes

* Sidewalks and curbs connect the civic/parking street frontages and corners.
* The civic double doors have a paved approach and planted landing.
* Two trees reuse the original planter kit, outside the reserved entrance walk.
* The garage has a visual asphalt apron with a shallow ramp and an actual cut
  in the visual pavement/curb mesh—not a second surface stacked over the curb.

The pass adds about **1,928 m²** of paving. The **56.65 m²** apron removes
**31.49 m²** of previous paving and **1.41 m²** of its curb cap. Existing road
triangles and lane/crossing markings are unchanged.

Paths, curb cuts, tree positions and paving widths are artist-inferred. This is
not a surveyed pedestrian network, accessibility audit, navigation mesh or
permission to drive through the garage. All original driving/building collision
remains unchanged. The driveway/curb ramp is visual-only.

## What is common logic?

There are **no Reno IDs or coordinates in the new framework code or profiles**.
City-specific road/building choices stay in ignored, data-only package plans.

| Shared component | Responsibility |
| --- | --- |
| `tools/city_pedestrian.py` | Read actual generated entrances; connect them to selected flat road sections; union paving; cut apron/curb; check obstacles and budgets; package results |
| `config/pedestrian_profile.json` | Bounded default sidewalk, curb, ramp, clearance and mesh-budget settings |
| `tools/city_design.py` | Shared source-road faces, source footprints, flat-section extraction and land geometry |
| `tools/paving_uv.py` | Existing metre-scale, curb-local paving charts and refinement—not a second UV implementation |
| `tools/gltf_mesh.py` | Shared embedded-glTF mesh/accessor writer, now used by both UV baking and pedestrian mesh replacement |
| `tools/city_finish.py` | Existing furniture geometry **and** ground-footprint checks; no duplicate planter implementation |
| Existing package/material code | Hashes, data-only loading, concrete/asphalt/curb shaders and F6/F9 restoration; no new runtime rendering path |

Only flat portions of a mixed-height road are used. Bridges, ramps, bank slopes,
water, other buildings and carriageways are excluded rather than flattened.
Existing kit footprints are checked before adding approaches or planters.
New planters must fit fully on their landing, clear the entrance walking strip,
and maintain road/building/water clearance. Cramped planter slots are skipped.

The original street file and every other inherited asset remain archived
byte-identically in the new package. The street override points to a new mesh:
its sidewalk/curb roles are rebuilt, while road/marking accessors stay untouched.
New sidewalks use the existing paving shader, with nine road-local charts and
**21,936 paving triangles**. The profile's bounded paving budget is 80,000.
The two reused planters add only **288 triangles**.

## Use in another area

Start with a designed/finished package containing reusable building design reports
and the generated street override:

```powershell
.\.venv\Scripts\python.exe -m tools.city_pedestrian `
  --city cities\my_finished_city\city.json --plan my_connections.json `
  --output cities\my_pedestrian_city --allow-private-design
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_building_integration_smoke.gd -- --city=res://cities/my_pedestrian_city/city.json
```

`examples/pedestrian_plan.json` illustrates the data-only plan format using only
synthetic demo IDs. It selects roads and buildings, pedestrian/driveway kind,
widths, landing dimensions and optional planter count. World-space entrance
coordinates are derived from shell reports; plan geometry overrides are rejected.
Entrances must face their assigned road within 35 m and have a clear approach.
Existing outputs, repeated passes and duplicate building connections are rejected.

`tests/test_city_pedestrian.py` builds a complete synthetic source using the shared
civic/parking and street plans, applies the finish, then applies that pedestrian
plan. It also verifies that the common rendering-repair tool can reprocess the
result using its hashed flat-road chart map. Run without private city data:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_city_pedestrian.py -v
```

## Executed checks and evidence

* **231 Python tests pass**, including 13 pedestrian/common-helper tests.
* New paving/apron has zero measured overlap with roads, buildings or water.
* Road and marking vertex arrays match the fallback exactly; all inherited
  asset file hashes are preserved.
* Godot 4.6.3 Compatibility import, UV witnesses, materials, F6/F9 and package
  integration pass on both the real and synthetic packages.
* All 50 building colliders / 892 non-target source render nodes remain.
  Collision signature is still
  `f885da32ab3c4b9719c95f3767422e3293223ce40d795fae02bc92e9ae78ece9`.
* Full driving loop: **705.71 m**, **0.863 m** maximum lateral error, all four
  bridge sections, no loop contacts/resets or airborne/off-road frames.
  Deliberate water reset and bridge-rail probes pass.
* Fixed-ground moving-camera shadows: **0 incorrect / 0 changing samples** in
  both First Street (1,264 observations / 348 shared positions) and the new
  pedestrian area (918 observations / 147 shared positions).
  New-area probe inputs account for the added planter shadows/occluders and
  raised paving heights; boundary/prop exclusions are shared by all views.
* Driven captures: civic **311.52 m**, parking **113.57 m**, without position
  writes, contact or reset. Synthetic real-control drive: **16.35 m**, grounded.

Local evidence: `work/pedestrian_v1/` (same final street/planting geometry),
`work/pedestrian_civic_driven_v2/`, `work/pedestrian_parking_driven_v2/`,
`work/shadow_pedestrian_first_street_v2/`, `work/shadow_pedestrian_new_area_v2/`.
Before views: `work/civic_parking_v2/`. Verification records are inside the
selected package's `verification/` directory.

Generated content remains ignored/private. Original source attribution and
redistribution restrictions are retained; no new imagery or inference was used.

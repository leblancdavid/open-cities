# First streets and architecture design pass

This architecture pass is retained at `cities/reno_streets_v1/city.json`.
The latest normal **local** game uses the subsequent
[surface/furniture finish](CITY_FINISH.md) at `cities/reno_finish_v2/`.
Fresh checkouts still run the synthetic demo; no Reno meshes, map data or design
selections were added to source Git.

## What's new

* **Five additional buildings**, alongside the unchanged Masonic replacement.
* Three reusable profiles: warm **brick retail**, **light storefront** and
  **modern office**. Source footprint and height retained; the seven-storey
  commercial building retains its seven floors.
* Storey-aware cornices, coherent window rows, framed shopfronts and controlled
  bevels. Each generated building remains one closed, outward-oriented shell,
  checked after float32 conversion.
* Road-facing frontage selection from map geometry, rather than always assuming
  north is the front.
* First Street sidewalks, clipped paved frontage aprons, visual curbs, edge lines,
  two-way double-yellow / one-way dashed-white treatment, and **three** illustrative
  crossings near named connected junctions.
* All original road-surface triangles (including bridge approaches) remain at
  their original coordinates; their replacement visual uses a new asphalt palette.
* Paving is clipped away from every road, building and water polygon. Flat
  sidewalk decoration excludes bridge/ramp clearance zones.

The new façades are **artist-inferred stylizations**, not photograph-derived
reconstructions or claims about the actual buildings' opening layouts/colors.
No new imagery, exact signage/logos, neural inference or network requests.
The original Masonic asset and its separate attribution/rights history are
preserved byte-for-byte.

Street widths and all decorative details remain approximate. Crossings and lane
paint are illustrative, **not real-world traffic guidance**. The existing amber
driving-test arrows are retained. Curbs/pavements are visual-only; they do not
add collision, pedestrian navigation or wheel/suspension behavior.

## Controls and comparisons

* **W/S, A/D, R, Tab:** unchanged driving/reset/overview.
* **F6:** original blockout / designed buildings and streets.
* **F7:** driving / current street inspection view.
* **N:** next clear street inspection view (**three** supplied in this package).
  Views with obstructed source-footprint sightlines are deliberately omitted.

Local comparison screenshots:
`work/city_design_capture/` — driven chase view, both street directions, block
overview and matched original versions. These are not tracked or distributed.

The earlier city remains intact:

```powershell
.\.venv\Scripts\python.exe -m tools.city_package select cities\reno\city.json
```

To return to this pass:

```powershell
.\.venv\Scripts\python.exe -m tools.city_package select cities\reno_streets_v1\city.json
```

## Reusable tool, private selection

Source-controlled **framework** pieces:

* `tools/city_design.py`: generates a new city package, never overwrites an
  existing city.
* `config/architecture_styles.json`: bounded, deterministic architectural styles;
  no real building IDs or imagery.
* `examples/design_plan.json`: small synthetic example with building/style and
  road selections.

The actual Reno plan is local:
`cities/reno/design_plans/first_street_pass1.json`, copied into the output's
`design/plan.json`. It contains the real IDs, artist settings and screenshot
camera choices. The output contains hashed design reports, per-building credits,
all original runtime assets and the new glTFs; the source map/collision JSON is
copied unchanged. The source package is never mutated or automatically selected.

Try the tool without real geographic data:

```powershell
.\.venv\Scripts\python.exe -m tools.city_design `
  --city examples\demo_city\city.json `
  --plan examples\design_plan.json `
  --output cities\synthetic_design_test --allow-private-design
```

For a real local package, supply your own plan in the same format. The current
tool operates on the generator's embedded glTF and named meshes. The shell
generator supports bounded **2–16 floors / 8–48 m**, with a per-building triangle
budget; it refuses unsupported/degenerate footprints rather than exporting noise.
This is not automatic citywide architecture inference.

After building, validate/import/test **before** selecting:

```powershell
.\.venv\Scripts\python.exe -m tools.city_package validate cities\synthetic_design_test\city.json
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_building_integration_smoke.gd -- --city=res://cities/synthetic_design_test/city.json
```

## Executed checks

* **169 Python tests pass**, including **11** new design-tool tests using only
  the synthetic fixture.
* Godot import and integration pass: all **50** original building colliders and
  static/water collision data match the verified baseline.
* **67** original render nodes selected (six buildings + batched road visuals);
  **994** other render nodes retain transform, bounds, visibility and surfaces.
* All seven replacement roots have identity rotation/scale and manifest
  translations. No extra collision. Comparison toggles never change physics.
* All three inspection rays hit their intended original building colliders.
  Inspection-camera activation/cycling tested in-engine.
* Full **712.81 m** reference loop passes: **705.71 m** actual travel,
  **0.863 m** maximum tracking error, **10,612** physics steps, no loop contacts/
  resets or airborne/off-road frames. River reset, rail impact and spawn reset
  still pass.
* Actual driven captures after **35.03 m**, without position writes, contacts
  or resets; fixed views then compare original/designed geometry.
* Original map, city glTF and Masonic glTF remain byte-identical to the earlier
  package. The synthetic-demo intersection/concavity/drive tests also still pass.

Records remain local under `cities/reno_streets_v1/verification/`.
Profiles/LOD bias are prototype choices, not a city-scale performance benchmark.
No redistribution approval is implied.

Next art passes can tackle the larger landmark towers and finer street materials,
then furniture/lighting, without changing the geographic/collision foundation.

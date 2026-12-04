# Shared architectural glazing

This pass is preserved in `cities/reno_glazing_v2/`; the selected package adds
[street wayfinding](STREET_WAYFINDING.md) in `cities/reno_wayfinding_v5/`. The approved pedestrian package
`cities/reno_pedestrian_v2/` remains untouched as the fallback.

## Visual change and limits

Eight buildings / 16 window and glazed-door material surfaces gain restrained
blue-grey sky tint, angle-dependent highlights and lower roughness. Each source
material's original colour is retained as its base, rather than replacing every
building's glazing with a single palette.

This is **opaque, stylized analytic glazing**, not ray-traced/screen-space scene
reflections, transparent interiors, photo reconstruction or a new lighting system.
Its sky/horizon/ground tint is calculated from world normals and the view ray.
It does not reflect actual neighbouring buildings. The shader uses no textures,
screen buffers, time animation, displacement or extra lights.

Parking bays/vehicle portals remain dark opaque recesses. Masonry, trim,
storefront framing, paving, planting and road geometry are untouched.
Optional world-anchored backing bands are bounded/filtered, but **disabled in
the selected profile** to avoid repeated shutter-like patterns.

## Reusable logic and opt-in data

* `config/architectural_glazing.json`: shared rendering defaults, named-material
  selection policy and excluded facade programs (`parking` by default).
* `tools/city_glazing.py`: inspect generated material names and design reports,
  annotate eligible building overrides and build a **new** package. No city IDs
  or coordinates in shared source.
* `game/shaders/architectural_glazing.gdshader`: fixed framework shader compatible
  with Godot's Compatibility renderer.
* `game/city_world.gd`: apply only explicitly named surfaces, cache by original
  colour, and restore exact previous overrides through the existing F6/F9 path.
* Python/GDScript package validators: bounded finite settings and duplicate-free
  material-name lists. Missing imported names fail explicitly, not silently.

The presentation profile optionally contains `architectural_glazing`. Building
override descriptors optionally contain `glazing_materials`, a list of source
material names. Both are plain data; packages cannot supply executable shaders.
Legacy packages without the optional fields retain their existing appearance.

```powershell
.\.venv\Scripts\python.exe -m tools.city_glazing `
  --city cities\my_finished_city\city.json --output cities\my_glazing_city
& $Godot --headless --editor --path . --import
& $Godot --headless --path . --script res://tests/godot_building_integration_smoke.gd -- --city=res://cities/my_glazing_city/city.json
```

`--profile` selects an alternative shared selection/render profile. Source output
must be separate/new; repeated passes are rejected. Every inherited asset remains
byte-identical. Only package annotations and new hashed glazing profile/report
files are added; no mesh or collision data is changed.

`tests/test_city_glazing.py` independently builds and finishes a synthetic
civic/parking city, then verifies target selection, skipped parking, asset
preservation, bounds and overwrite guards. It needs no private city data.

## Executed verification

* **240 Python tests pass**, including nine glazing/package tests.
* Godot 4.6.3 Compatibility shader/render and package integration pass.
* Actual imported material names, source colours and all 16 assignments checked.
  Non-selected surfaces and parking recesses remain untouched.
* F6/F9 restore prior materials, lighting and visibility. Legacy demo has
  zero implicit glazing assignments.
* All 50 building colliders, 892 non-target source nodes, geometry counts and
  original collision signature remain:
  `f885da32ab3c4b9719c95f3767422e3293223ce40d795fae02bc92e9ae78ece9`.
* Full loop: **705.71 m**, **0.863 m** max lateral error, all four bridges,
  no loop contacts/resets or airborne/off-road frames. River-reset/rail probes pass.
* Moving-camera shadow probes: **0 incorrect / 0 changing samples** in First
  Street (1,264 observations / 348 shared positions) and the pedestrian area
  (918 observations / 147 shared positions).
* Synthetic glazed city passes integration and **16.35 m** of actual driving,
  grounded and without contact.

Local paired images: `work/glazing_v2/*_before.png` / `*_after.png`.
`tests/godot_glazing_capture.gd` changes **only glass material overrides** while
holding camera, lighting, paving, furniture and geometry fixed. Its four views
all show measurable changed samples; no whole-scene F9 comparison is mistaken
for glass-only evidence. It accepts `--capture-views=res://...json` (camera array)
and `--capture-output=res://work/...`.

Driven evidence: `work/glazing_driven_v2/`, after **35.03 m** of actual
steering/throttle travel without position writes, contact or reset.
Shadow evidence: `work/shadow_glazing_first_street_v2/` and
`work/shadow_glazing_new_area_v2/`. Verification records stay inside the package.

All generated content remains local/ignored. Existing attribution and
redistribution restrictions are preserved; no new imagery or inference was used.
